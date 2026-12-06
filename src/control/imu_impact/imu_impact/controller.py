import math
from dataclasses import dataclass
from typing import Optional, Tuple

#定义撞击这个数据类
@dataclass
class ImpactDecision:
    state: str
    velocity: Optional[Tuple[float, float, float]] = None
    active: bool = False
    reason: str = ''

#此处的set_parameters与ros2无关，是它自己的方法
class ImuImpactController:
    def __init__(self, impact_speed, retreat_speed, approach_timeout,
                 retreat_timeout, impact_acceleration_delta,
                 impact_imu_hold, min_approach_time):
        self.set_parameters(
            impact_speed, retreat_speed, approach_timeout, retreat_timeout,
            impact_acceleration_delta, impact_imu_hold, min_approach_time)
        self.state = 'IDLE'
        self.done_reason = ''
        self.started_at = self.impact_since = self.retreat_started_at = None

    def set_parameters(self, impact_speed, retreat_speed, approach_timeout,
                       retreat_timeout,
                       impact_acceleration_delta, impact_imu_hold,
                       min_approach_time):
        values = (
            impact_speed, retreat_speed, approach_timeout, retreat_timeout,
            impact_acceleration_delta, impact_imu_hold,
            min_approach_time)
        if (not all(math.isfinite(float(value)) for value in values) or
                not all(float(value) > 0 for value in values[:-1]) or
                float(min_approach_time) < 0):
            raise ValueError('impact controller parameters must be finite')
        self.impact_speed = float(impact_speed)
        self.retreat_speed = float(retreat_speed)
        self.approach_timeout = float(approach_timeout)
        self.retreat_timeout = float(retreat_timeout)
        self.impact_acceleration_delta = float(impact_acceleration_delta)
        self.impact_imu_hold = float(impact_imu_hold)
        self.min_approach_time = float(min_approach_time)

    def start(self, now):
        if self.state not in ('IDLE', 'DONE'):
            return False
        self.state = 'APPROACH'
        self.done_reason = ''
        self.started_at = float(now)
        self.impact_since = None
        self.retreat_started_at = None
        return True

    def cancel(self, reason='CANCELED'):
        self.state = 'DONE'
        self.done_reason = reason
        self.impact_since = None
        self.retreat_started_at = None
        return ImpactDecision(
            'DONE', velocity=(0., 0., 0.), active=False, reason=reason)

    def step(self, now, acceleration_delta, imu_fresh):
        now = float(now)
        if self.state == 'IDLE':
            return ImpactDecision('IDLE')
        if self.state == 'DONE':
            return ImpactDecision(
                'DONE', velocity=(0., 0., 0.), active=False,
                reason=self.done_reason or 'IMPACT_DONE')

        if self.state == 'APPROACH':
            if now - self.started_at >= self.approach_timeout:
                return self._begin_retreat(now, 'APPROACH_TIMEOUT')
            if not imu_fresh:
                self.impact_since = None
                return ImpactDecision(
                    'APPROACH', velocity=(0., 0., 0.), active=True,
                    reason='WAITING_FOR_IMU')

            elapsed = now - self.started_at
            if (elapsed >= self.min_approach_time and
                    acceleration_delta >= self.impact_acceleration_delta):
                if self.impact_since is None:
                    self.impact_since = now
            else:
                self.impact_since = None
            if (self.impact_since is not None and
                    now - self.impact_since >= self.impact_imu_hold):
                return self._begin_retreat(now, 'IMU_CONTACT_CONFIRMED')
            return ImpactDecision(
                'APPROACH', velocity=(self.impact_speed, 0., 0.),
                active=True)
        if self.state == 'RETREAT':
            if now - self.retreat_started_at >= self.retreat_timeout:
                return self._finish('RETREAT_COMPLETE')
            return ImpactDecision(
                'RETREAT', velocity=(-self.retreat_speed, 0., 0.),
                active=True)
        raise RuntimeError(f'unknown impact controller state: {self.state}')

    def _begin_retreat(self, now, reason):
        self.state = 'RETREAT'
        self.retreat_started_at = now
        self.impact_since = None
        return ImpactDecision(
            'RETREAT', velocity=(-self.retreat_speed, 0., 0.),
            active=True, reason=reason)

    def _finish(self, reason):
        self.state = 'DONE'
        self.done_reason = reason
        self.impact_since = None
        return ImpactDecision(
            'DONE', velocity=(0., 0., 0.), active=False, reason=reason)
