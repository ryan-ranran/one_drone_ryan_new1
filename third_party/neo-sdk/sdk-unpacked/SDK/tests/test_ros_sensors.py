"""Host-side sensor conversion, calibration HTTP and bounded IMU queue tests."""
import json,queue,sys,types,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'python'))
from robobaton_sdk import Device
from robobaton_sdk.ros_adapter import convert_imu,convert_camera_info,Samples,DeviceTime
from test_sdk import HttpServer

def calibration(source='saved'):
    return {'source':source,'camera':{'model':'ds','width':544,'height':640,'intrinsics':{'fx':300,'fy':301,'cx':271.5,'cy':319.5,'xi':.5,'alpha':.6}},
            'T_cam_imu':[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]],'camera_imu_time_offset_s':-.002,
            'imu':{'sample_rate_hz':200,'gyroscope_noise_density':.001,'gyroscope_random_walk':.001,'accelerometer_noise_density':.001,'accelerometer_random_walk':.001}}

class Sensors(unittest.TestCase):
    def test_device_relative_time_plus_node_start(self):
        clock=DeviceTime(1800000000*10**9+999999999)
        sample={'header':{'stamp':{'sec':12,'nanosec':2}}}
        self.assertEqual(clock.split(sample),(1800000013,1))
        self.assertEqual(clock.split(sample),clock.split(sample))
        sample['header']['stamp']={'sec':12,'nanosec':5000002}
        self.assertEqual(clock.split(sample),(1800000013,5000001))
        sample['header']['stamp']=None
        self.assertIsNone(clock.split(sample))
        with self.assertRaises(ValueError):DeviceTime(0)
    def test_imu_units_and_unknown_orientation(self):
        sample={'header':{'seq':'9007199254740993','stamp':{'sec':12,'nanosec':2}},'linear_acceleration':{'x':1,'y':-2,'z':9.81},'angular_velocity':{'x':.1,'y':.2,'z':-.3}}
        msg=types.SimpleNamespace(header=types.SimpleNamespace(),linear_acceleration=types.SimpleNamespace(),angular_velocity=types.SimpleNamespace())
        result=convert_imu(sample,msg,'host','neo_imu')
        self.assertEqual(result.linear_acceleration.z,9.81)
        self.assertEqual(result.angular_velocity.z,-.3)
        self.assertEqual(result.orientation_covariance[0],-1)
        self.assertEqual(result.angular_velocity_covariance,[0.0]*9)
        sample['linear_acceleration']['x']=float('nan')
        with self.assertRaises(ValueError):convert_imu(sample,msg,'host','neo_imu')
    def test_camera_info_ros1_and_ros2(self):
        for upper in (False,True):
            names=['D','K','R','P'] if upper else ['d','k','r','p']
            msg=types.SimpleNamespace(header=types.SimpleNamespace(),**dict.fromkeys(names))
            convert_camera_info(calibration(),msg,'same-image-stamp','optical',{'width':544,'height':640})
            self.assertEqual(msg.distortion_model,'double_sphere')
            self.assertEqual(getattr(msg,names[0]),[.5,.6])
            self.assertEqual(getattr(msg,names[1]),[300.,0.,271.5,0.,301.,319.5,0.,0.,1.])
            self.assertEqual(getattr(msg,names[3]),[0.]*12)
            convert_camera_info(calibration('default'),msg,'stamp','optical',{'width':544,'height':640})
            self.assertEqual(getattr(msg,names[1]),[0.]*9)
            with self.assertRaises(ValueError):convert_camera_info(calibration(),msg,'stamp','optical',{'width':1080,'height':1280})
    def test_calibration_http_in_standalone_sdk(self):
        value=calibration()
        with HttpServer(json.dumps(value).encode(),content_type='application/json') as server:
            self.assertEqual(Device(server.origin).calibration_parameters(),value)
            self.assertEqual(server.paths,['/api/calibration/parameters'])
    def test_imu_queue_retains_order_and_fails_on_overflow(self):
        worker=Samples.__new__(Samples);worker.channel='imu';worker.error=None;worker.items=queue.Queue(maxsize=2)
        worker._put(1);worker._put(2)
        with self.assertRaises(BufferError):worker._put(3)
        self.assertEqual(worker.latest(),1);self.assertEqual(worker.latest(),2)
        worker._put(ValueError('stream failed'))
        with self.assertRaises(ValueError):worker.latest()

if __name__=='__main__':unittest.main()
