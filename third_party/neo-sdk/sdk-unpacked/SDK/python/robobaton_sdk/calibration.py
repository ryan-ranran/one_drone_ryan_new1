"""Public DS calibration schema; no device IO or hidden defaults."""
import math

NOISE=('gyroscope_noise_density','gyroscope_random_walk','accelerometer_noise_density','accelerometer_random_walk')
def validate(value):
    def fields(v,keys):
        if not isinstance(v,dict) or set(v)!=set(keys):raise ValueError('Unexpected calibration fields')
    def finite(v):return type(v) in (int,float) and math.isfinite(v)
    keys=['camera','T_cam_imu','camera_imu_time_offset_s','imu']
    if isinstance(value,dict) and 'source' in value:
        keys.append('source')
        if value['source'] not in ('default','saved'):raise ValueError('Invalid calibration source')
    fields(value,keys)
    c=value['camera'];fields(c,('model','width','height','intrinsics'))
    if c['model']!='ds' or type(c['width']) is not int or c['width']!=544 or type(c['height']) is not int or c['height']!=640:raise ValueError('Only DS 544x640 is supported')
    k=c['intrinsics'];fields(k,('fx','fy','cx','cy','xi','alpha'))
    if not all(finite(v) for v in k.values()) or k['fx']<=0 or k['fy']<=0 or not 0<k['alpha']<1:raise ValueError('Invalid DS intrinsics')
    offset=value['camera_imu_time_offset_s']
    if not finite(offset) or abs(offset)>.1:raise ValueError('Time offset must be within +/-0.1 s')
    imu=value['imu'];fields(imu,('sample_rate_hz',*NOISE))
    if type(imu['sample_rate_hz']) is not int or imu['sample_rate_hz']!=200 or not all(finite(imu[n]) and imu[n]>0 for n in NOISE):raise ValueError('Invalid 200 Hz IMU noise parameters')
    t=value['T_cam_imu']
    if not isinstance(t,list) or len(t)!=4 or any(not isinstance(r,list) or len(r)!=4 or not all(finite(x) for x in r) for r in t):raise ValueError('Expected a finite 4x4 transform')
    if any(abs(t[3][i]-(1 if i==3 else 0))>1e-9 for i in range(4)):raise ValueError('Invalid last transform row')
    for i in range(3):
        if abs(sum(t[a][i]*t[a][3] for a in range(3)))>10:raise ValueError('Extrinsic translation too large')
        for j in range(3):
            if abs(sum(t[a][i]*t[a][j] for a in range(3))-(1 if i==j else 0))>1e-5:raise ValueError('Rotation must be orthonormal')
    a,b,c=t[:3];det=a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0])
    if abs(det-1)>1e-5:raise ValueError('Rotation determinant must be +1')
    return value
