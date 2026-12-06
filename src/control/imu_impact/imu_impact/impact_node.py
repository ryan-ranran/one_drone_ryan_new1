import math
from collections import deque

import rclpy
from geometry_msgs.msg import TwistStamped
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import (DurabilityPolicy, QoSProfile, ReliabilityPolicy,
                       qos_profile_sensor_data)
from sensor_msgs.msg import Imu
from std_msgs.msg import Bool, String
from std_srvs.srv import Trigger

from imu_impact.controller import ImuImpactController


class ImuImpactNode(Node):
    def __init__(self):
        super().__init__('imu_impact')
        defaults = dict(
            imu_topic='/mavros/imu/data',
            flight_state_topic='/flight_state',
            command_topic='/imu_impact/command',
            active_topic='/imu_impact/active',
            state_topic='/imu_impact/state',
            imu_timeout=.3,
            imu_baseline_samples=30,
            impact_speed=.4,
            retreat_speed=.25,
            approach_timeout=8.,
            retreat_timeout=5.,
            impact_acceleration_delta=3.,
            impact_imu_hold=.05,
            min_approach_time=.2)
        for name, value in defaults.items():
            self.declare_parameter(name, value)
        self.controller = ImuImpactController(
            *[self.p(name) for name in (
                'impact_speed', 'retreat_speed', 'approach_timeout',
                'retreat_timeout',
                'impact_acceleration_delta', 'impact_imu_hold',
                'min_approach_time')])
        self.sample_count = int(self.p('imu_baseline_samples'))
        if self.sample_count <= 0:
            raise ValueError('imu_baseline_samples must be positive')
        if (not math.isfinite(float(self.p('imu_timeout'))) or
                float(self.p('imu_timeout')) <= 0):
            raise ValueError('imu_timeout must be positive and finite')
        self.imu_at = -math.inf
        self.flight_state = 'IDLE'
        self.acceleration_samples = deque(maxlen=self.sample_count)
        self.acceleration_delta = 0.
        self.impact_seen_by_bridge = False
        self.active = False
        self.command_pub = self.create_publisher(
            TwistStamped, str(self.p('command_topic')), 1)
        latched = QoSProfile(
            depth=1, reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.active_pub = self.create_publisher(
            Bool, str(self.p('active_topic')), latched)
        self.state_pub = self.create_publisher(
            String, str(self.p('state_topic')), latched)
        self.active_pub.publish(Bool(data=False))
        self.state_pub.publish(String(data='IDLE'))
        self.create_subscription(
            Imu, str(self.p('imu_topic')), self.on_imu,
            qos_profile_sensor_data)
        self.create_subscription(
            String, str(self.p('flight_state_topic')),
            self.on_flight_state, 1)
        #接受用户的服务    
        self.create_service(Trigger, '/imu_impact/start', self.start)
        self.create_service(Trigger, '/imu_impact/cancel', self.cancel)
        self.create_timer(.05, self.step)

    def p(self, name):
        return self.get_parameter(name).value

    def now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def on_imu(self, msg):
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        a = msg.linear_acceleration
        sample = (float(a.x), float(a.y), float(a.z))
        if (not -0.05 <= self.now() - stamp <= float(self.p('imu_timeout')) or
                not all(math.isfinite(value) for value in sample)):
            return
        if len(self.acceleration_samples) == self.sample_count:
            baseline = tuple(
                sum(item[index] for item in self.acceleration_samples) /
                self.sample_count
                for index in range(3))
            self.acceleration_delta = math.dist(sample, baseline)
        self.acceleration_samples.append(sample)
        self.imu_at = self.now()

    def on_flight_state(self, msg):
        self.flight_state = str(msg.data)
        if not self.active:
            return
        if self.flight_state == 'IMPACT':
            self.impact_seen_by_bridge = True
        elif self.impact_seen_by_bridge or self.flight_state not in ('HOLD', 'CRUISE'):
            self.abort('FLIGHT_CONTROL_LEFT_IMPACT')

    def start(self, _request, response):
        if self.controller.state not in ('IDLE', 'DONE'):
            response.success = False
            response.message = 'IMU impact is already active'
            return response
        if self.flight_state not in ('HOLD', 'CRUISE'):
            response.success = False
            response.message = 'IMU impact requires HOLD or CRUISE'
            return response
        if not self.imu_fresh() or len(self.acceleration_samples) < self.sample_count:
            response.success = False
            response.message = 'Fresh IMU baseline required'
            return response
        try:
            self.controller.set_parameters(
                *[self.p(name) for name in (
                    'impact_speed', 'retreat_speed', 'approach_timeout',
                    'retreat_timeout',
                    'impact_acceleration_delta', 'impact_imu_hold',
                    'min_approach_time')])
        except ValueError as error:
            response.success = False
            response.message = str(error)
            return response
        self.impact_seen_by_bridge = False
        response.success = self.controller.start(self.now())
        if response.success:
            #最重要的是把active明确为正确的
            self.active = True
            self.active_pub.publish(Bool(data=True))
            self.state_pub.publish(String(data='APPROACH'))
            response.message = (
                f'IMU impact started at {float(self.p("impact_speed")):.2f} m/s')
        else:
            response.message = 'IMU impact controller unavailable'
        return response

    def cancel(self, _request, response):
        response.success = self.active
        response.message = ('IMU impact cancelled' if response.success
                            else 'IMU impact is not active')
        if self.active:
            self.abort('CANCELED_BY_SERVICE')
        return response

    def abort(self, reason):
        self.controller.cancel(reason)
        self.active = False
        self.active_pub.publish(Bool(data=False))
        self.state_pub.publish(String(data=reason))

    def imu_fresh(self):
        age = self.now() - self.imu_at
        return 0 <= age <= float(self.p('imu_timeout'))

    def step(self):
        result = self.controller.step(
            self.now(), self.acceleration_delta, self.imu_fresh())
        if result.state == 'IDLE':
            return
        self.state_pub.publish(String(data=result.reason or result.state))
        if result.velocity is not None:
            command = TwistStamped()
            command.header.stamp = self.get_clock().now().to_msg()
            command.header.frame_id = 'base_link'
            command.twist.linear.x, command.twist.linear.y, \
                command.twist.linear.z = map(float, result.velocity)
            self.command_pub.publish(command)
        if self.active != result.active:
            self.active = result.active
            self.active_pub.publish(Bool(data=result.active))


def main(args=None):
    rclpy.init(args=args)
    node = ImuImpactNode()
    try:
        rclpy.spin(node)
    except (ExternalShutdownException, KeyboardInterrupt):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
