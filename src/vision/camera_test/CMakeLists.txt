cmake_minimum_required(VERSION 3.8)
project(camera_test)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_BUILD_TYPE Release)

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(OpenCV REQUIRED COMPONENTS core imgcodecs imgproc)

add_executable(v4l2_stereo src/v4l2_stereo.cpp)
target_include_directories(v4l2_stereo PRIVATE ${OpenCV_INCLUDE_DIRS})
ament_target_dependencies(v4l2_stereo rclcpp sensor_msgs)
target_link_libraries(v4l2_stereo ${OpenCV_LIBS})

if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(v4l2_stereo PRIVATE -Wall -Wextra -Wpedantic -O3)
endif()

install(TARGETS v4l2_stereo DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY launch DESTINATION share/${PROJECT_NAME})

ament_package()
