```bash
source /opt/ros/humble/setup.bash

ros2 run mavros mavros_node --ros-args \
  -p fcu_url:=/dev/ttyAS3:115200 \
  -p target_system_id:=1 \
  -p target_component_id:=1
```  

```bash
  ros2 topic echo /mavros/state --once
```