#include <cerrno>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <system_error>
#include <vector>

#include <fcntl.h>
#include <linux/videodev2.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include <opencv2/core.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/camera_info.hpp>
#include <sensor_msgs/msg/compressed_image.hpp>
#include <sensor_msgs/msg/image.hpp>

namespace camera_test
{

using Clock = std::chrono::steady_clock;

class V4l2Stereo : public rclcpp::Node
{
public:
  V4l2Stereo(): Node("v4l2_stereo")
  {
    device_ = declare_parameter<std::string>(
      "device",
      "/dev/v4l/by-id/usb-USB_Camera_USB_Camera_01.00.00-video-index0");
    width_ = declare_parameter<int>("width", 1280);
    height_ = declare_parameter<int>("height", 480);
    fps_ = declare_parameter<int>("fps", 120);
    publish_bgr8_ = declare_parameter<bool>("publish_bgr8", false);
    publish_mjpeg_ = declare_parameter<bool>("publish_mjpeg", false);
    frame_id_ = declare_parameter<std::string>("frame_id", "ov9782_camera");
    left_topic_ = declare_parameter<std::string>("left_topic", "/camera/ov9782/left/image_raw");
    right_topic_ = declare_parameter<std::string>("right_topic", "/camera/ov9782/right/image_raw");
    left_info_topic_ = declare_parameter<std::string>(
      "left_info_topic", "/camera/ov9782/left/camera_info");
    right_info_topic_ = declare_parameter<std::string>(
      "right_info_topic", "/camera/ov9782/right/camera_info");
    combined_topic_ = declare_parameter<std::string>("combined_topic", "/camera/ov9782/combined/image_compressed");
    buffer_count_ = declare_parameter<int>("buffer_count", 4);
    left_intrinsics_ = declare_parameter<std::vector<double>>(
      "left_intrinsics", std::vector<double>{});
    left_distortion_ = declare_parameter<std::vector<double>>(
      "left_distortion", std::vector<double>{});
    right_intrinsics_ = declare_parameter<std::vector<double>>(
      "right_intrinsics", std::vector<double>{});
    right_distortion_ = declare_parameter<std::vector<double>>(
      "right_distortion", std::vector<double>{});

    if (width_ <= 0 || width_ % 2 != 0 || height_ <= 0 || fps_ <= 0 ||
      buffer_count_ < 2)
    {
      throw std::invalid_argument(
              "width must be positive and even; height, fps and buffer_count must be valid");
    }
    validate_camera_info(
      "left", left_intrinsics_, left_distortion_);
    validate_camera_info(
      "right", right_intrinsics_, right_distortion_);

    auto qos = rclcpp::SensorDataQoS().keep_last(1);
    left_publisher_ = create_publisher<sensor_msgs::msg::Image>(left_topic_, qos);
    right_publisher_ = create_publisher<sensor_msgs::msg::Image>(right_topic_, qos);
    left_info_publisher_ =
      create_publisher<sensor_msgs::msg::CameraInfo>(left_info_topic_, qos);
    right_info_publisher_ =
      create_publisher<sensor_msgs::msg::CameraInfo>(right_info_topic_, qos);
    if (publish_mjpeg_) {
      compressed_publisher_ =
        create_publisher<sensor_msgs::msg::CompressedImage>(combined_topic_, qos);
    }
    //在异常时关闭自己的资源
    try {
      open_device();
      configure_device();
      map_buffers();
      start_stream();
      stats_started_at_ = Clock::now();
    } catch (...) {
      stop_stream();
      unmap_buffers();
      if (fd_ >= 0) {
        close(fd_);
        fd_ = -1;
      }
      throw;
    }
  }
  //在结束时用析构函数关闭资源
  ~V4l2Stereo() override
  {
    stop_stream();
    unmap_buffers();
    if (fd_ >= 0) {
      close(fd_);
      fd_ = -1;
    }
  }

  void capture_once()
  {
    v4l2_buffer buffer{};
    buffer.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    buffer.memory = V4L2_MEMORY_MMAP;
    const auto read_started = Clock::now();
    ioctl_retry(VIDIOC_DQBUF, &buffer, "VIDIOC_DQBUF");
    const auto read_finished = Clock::now();

    if (buffer.index >= buffers_.size()) {
      queue_buffer(buffer.index);
      throw std::runtime_error("V4L2 returned an invalid buffer index");
    }

    try {
      const auto * bytes =
        static_cast<const std::uint8_t *>(buffers_[buffer.index].data);
      const cv::Mat jpeg(1, static_cast<int>(buffer.bytesused), CV_8UC1,
        const_cast<std::uint8_t *>(bytes));
      const int decode_flags = publish_bgr8_ ? cv::IMREAD_COLOR : cv::IMREAD_GRAYSCALE;
      const cv::Mat combined = cv::imdecode(jpeg, decode_flags);
      const auto decode_finished = Clock::now();

      if (combined.empty() ||
        combined.cols != width_ || combined.rows != height_)
      {
        throw std::runtime_error(
                "decoded frame size does not match configured " +
                std::to_string(width_) + "x" + std::to_string(height_));
      }

      const auto stamp = now();
      const int half_width = width_ / 2;
      const cv::Rect left_region(0, 0, half_width, height_);
      const cv::Rect right_region(half_width, 0, half_width, height_);
      const cv::Mat left = combined(left_region);
      const cv::Mat right = combined(right_region);

      left_publisher_->publish(make_image(left, stamp, frame_id_ + "_left"));
      right_publisher_->publish(make_image(right, stamp, frame_id_ + "_right"));
      left_info_publisher_->publish(
        make_camera_info(
          left_intrinsics_, left_distortion_, stamp, frame_id_ + "_left"));
      right_info_publisher_->publish(
        make_camera_info(
          right_intrinsics_, right_distortion_, stamp, frame_id_ + "_right"));
      if (publish_mjpeg_ && compressed_publisher_) {
        auto message = std::make_unique<sensor_msgs::msg::CompressedImage>();
        message->header.stamp = stamp;
        message->header.frame_id = frame_id_;
        message->format = "jpeg";
        message->data.assign(bytes, bytes + buffer.bytesused);
        compressed_publisher_->publish(std::move(message));
      }

      const auto publish_finished = Clock::now();
      ++published_frames_;
      read_ms_ += milliseconds(read_started, read_finished);
      decode_ms_ += milliseconds(read_finished, decode_finished);
      publish_ms_ += milliseconds(decode_finished, publish_finished);

      if (published_frames_ % stats_interval_ == 0) {
        const auto elapsed = std::chrono::duration<double>(
          publish_finished - stats_started_at_).count();
        RCLCPP_INFO(
          get_logger(),
          "stereo fps=%.1f read=%.2fms decode=%.2fms publish=%.2fms bytes=%u",
          static_cast<double>(stats_interval_) / elapsed,
          read_ms_ / stats_interval_,
          decode_ms_ / stats_interval_,
          publish_ms_ / stats_interval_,
          buffer.bytesused);
        stats_started_at_ = publish_finished;
        read_ms_ = 0.0;
        decode_ms_ = 0.0;
        publish_ms_ = 0.0;
      }
    } catch (...) {
      queue_buffer(buffer.index);
      throw;
    }

    queue_buffer(buffer.index);
  }

private:
  struct MappedBuffer
  {
    void * data = MAP_FAILED;
    std::size_t length = 0;
  };

  static double milliseconds(const Clock::time_point start, const Clock::time_point end)
  {
    return std::chrono::duration<double, std::milli>(end - start).count();
  }

  static void validate_camera_info(
    const std::string & side, const std::vector<double> & intrinsics,
    const std::vector<double> & distortion)
  {
    if (intrinsics.size() != 4 || distortion.size() != 4) {
      throw std::invalid_argument(
              side + " camera info requires four intrinsics and four distortion coefficients");
    }
    for (const double value : intrinsics) {
      if (!std::isfinite(value)) {
        throw std::invalid_argument(side + " intrinsics must be finite");
      }
    }
    for (const double value : distortion) {
      if (!std::isfinite(value)) {
        throw std::invalid_argument(side + " distortion coefficients must be finite");
      }
    }
    if (intrinsics[0] <= 0.0 || intrinsics[1] <= 0.0) {
      throw std::invalid_argument(side + " focal lengths must be positive");
    }
  }

  std::unique_ptr<sensor_msgs::msg::CameraInfo> make_camera_info(
    const std::vector<double> & intrinsics, const std::vector<double> & distortion,
    const builtin_interfaces::msg::Time & stamp, const std::string & frame_id) const
  {
    auto message = std::make_unique<sensor_msgs::msg::CameraInfo>();
    message->header.stamp = stamp;
    message->header.frame_id = frame_id;
    message->width = static_cast<std::uint32_t>(width_ / 2);
    message->height = static_cast<std::uint32_t>(height_);
    message->distortion_model = "plumb_bob";
    message->d = distortion;
    const double fx = intrinsics[0];
    const double fy = intrinsics[1];
    const double cx = intrinsics[2];
    const double cy = intrinsics[3];
    message->k = {
      fx, 0.0, cx,
      0.0, fy, cy,
      0.0, 0.0, 1.0
    };
    message->r = {
      1.0, 0.0, 0.0,
      0.0, 1.0, 0.0,
      0.0, 0.0, 1.0
    };
    message->p = {
      fx, 0.0, cx, 0.0,
      0.0, fy, cy, 0.0,
      0.0, 0.0, 1.0, 0.0
    };
    return message;
  }

  static int checked_ioctl(int fd, unsigned long request, void * argument)
  {
    int result;
    do {
      result = ioctl(fd, request, argument);
    } while (result < 0 && errno == EINTR);
    return result;
  }

  void ioctl_retry(unsigned long request, void * argument, const char * operation)
  {
    if (checked_ioctl(fd_, request, argument) < 0) {
      throw std::system_error(errno, std::generic_category(), operation);
    }
  }

  void open_device()
  {
    fd_ = open(device_.c_str(), O_RDWR | O_CLOEXEC);
    if (fd_ < 0) {
      throw std::system_error(errno, std::generic_category(), "open " + device_);
    }

    v4l2_capability capability{};
    ioctl_retry(VIDIOC_QUERYCAP, &capability, "VIDIOC_QUERYCAP");
    if ((capability.capabilities & V4L2_CAP_VIDEO_CAPTURE) == 0 ||
      (capability.capabilities & V4L2_CAP_STREAMING) == 0)
    {
      throw std::runtime_error(device_ + " is not a streaming V4L2 capture device");
    }
  }

  void configure_device()
  {
    v4l2_format format{};
    format.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    format.fmt.pix.width = static_cast<unsigned int>(width_);
    format.fmt.pix.height = static_cast<unsigned int>(height_);
    format.fmt.pix.pixelformat = V4L2_PIX_FMT_MJPEG;
    format.fmt.pix.field = V4L2_FIELD_NONE;
    ioctl_retry(VIDIOC_S_FMT, &format, "VIDIOC_S_FMT");

    if (format.fmt.pix.pixelformat != V4L2_PIX_FMT_MJPEG ||
      format.fmt.pix.width != static_cast<unsigned int>(width_) ||
      format.fmt.pix.height != static_cast<unsigned int>(height_))
    {
      throw std::runtime_error(
              "camera did not accept MJPEG " + std::to_string(width_) + "x" +
              std::to_string(height_));
    }

    v4l2_streamparm parameter{};
    parameter.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    parameter.parm.capture.timeperframe.numerator = 1;
    parameter.parm.capture.timeperframe.denominator = static_cast<unsigned int>(fps_);
    ioctl_retry(VIDIOC_S_PARM, &parameter, "VIDIOC_S_PARM");

    const auto numerator = parameter.parm.capture.timeperframe.numerator;
    const auto denominator = parameter.parm.capture.timeperframe.denominator;
    if (numerator == 0) {
      throw std::runtime_error("camera returned an invalid frame rate");
    }
    const double actual_fps = static_cast<double>(denominator) / numerator;

    RCLCPP_INFO(
      get_logger(), "configured %s as MJPEG %dx%d at %.2f FPS using %d MMAP buffers",
      device_.c_str(), width_, height_, actual_fps, buffer_count_);
  }

  void map_buffers()
  {
    v4l2_requestbuffers request{};
    request.count = static_cast<unsigned int>(buffer_count_);
    request.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    request.memory = V4L2_MEMORY_MMAP;
    ioctl_retry(VIDIOC_REQBUFS, &request, "VIDIOC_REQBUFS");
    if (request.count < 2) {
      throw std::runtime_error("camera did not provide enough MMAP buffers");
    }

    buffers_.resize(request.count);
    for (std::size_t index = 0; index < buffers_.size(); ++index) {
      v4l2_buffer buffer{};
      buffer.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
      buffer.memory = V4L2_MEMORY_MMAP;
      buffer.index = static_cast<unsigned int>(index);
      ioctl_retry(VIDIOC_QUERYBUF, &buffer, "VIDIOC_QUERYBUF");

      buffers_[index].length = buffer.length;
      buffers_[index].data = mmap(
        nullptr, buffer.length, PROT_READ | PROT_WRITE, MAP_SHARED, fd_, buffer.m.offset);
      if (buffers_[index].data == MAP_FAILED) {
        throw std::system_error(errno, std::generic_category(), "mmap V4L2 buffer");
      }
      queue_buffer(static_cast<unsigned int>(index));
    }
  }

  void queue_buffer(unsigned int index)
  {
    v4l2_buffer buffer{};
    buffer.type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    buffer.memory = V4L2_MEMORY_MMAP;
    buffer.index = index;
    ioctl_retry(VIDIOC_QBUF, &buffer, "VIDIOC_QBUF");
  }

  void start_stream()
  {
    const int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    ioctl_retry(VIDIOC_STREAMON, const_cast<int *>(&type), "VIDIOC_STREAMON");
    streaming_ = true;
  }

  void stop_stream()
  {
    if (!streaming_) {
      return;
    }
    const int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
    checked_ioctl(fd_, VIDIOC_STREAMOFF, const_cast<int *>(&type));
    streaming_ = false;
  }

  void unmap_buffers()
  {
    for (auto & buffer : buffers_) {
      if (buffer.data != MAP_FAILED) {
        munmap(buffer.data, buffer.length);
        buffer.data = MAP_FAILED;
      }
    }
    buffers_.clear();
  }

  std::unique_ptr<sensor_msgs::msg::Image> make_image(
    const cv::Mat & image, const builtin_interfaces::msg::Time & stamp,
    const std::string & frame_id) const
  {
    auto message = std::make_unique<sensor_msgs::msg::Image>();
    message->header.stamp = stamp;
    message->header.frame_id = frame_id;
    message->height = static_cast<std::uint32_t>(image.rows);
    message->width = static_cast<std::uint32_t>(image.cols);
    message->encoding = publish_bgr8_ ? "bgr8" : "mono8";
    message->is_bigendian = false;
    message->step = static_cast<std::uint32_t>(image.cols * image.elemSize());
    message->data.resize(message->step * message->height);

    for (int row = 0; row < image.rows; ++row) {
      std::memcpy(
        message->data.data() + static_cast<std::size_t>(row) * message->step,
        image.ptr(row), message->step);
    }
    return message;
  }

  std::string device_;
  std::string frame_id_;
  std::string left_topic_;
  std::string right_topic_;
  std::string left_info_topic_;
  std::string right_info_topic_;
  std::string combined_topic_;
  std::vector<double> left_intrinsics_;
  std::vector<double> left_distortion_;
  std::vector<double> right_intrinsics_;
  std::vector<double> right_distortion_;
  int width_ = 1280;
  int height_ = 480;
  int fps_ = 120;
  int buffer_count_ = 4;
  bool publish_bgr8_ = false;
  bool publish_mjpeg_ = false;
  int fd_ = -1;
  bool streaming_ = false;
  std::vector<MappedBuffer> buffers_;
  rclcpp::Publisher<sensor_msgs::msg::Image>::SharedPtr left_publisher_;
  rclcpp::Publisher<sensor_msgs::msg::Image>::SharedPtr right_publisher_;
  rclcpp::Publisher<sensor_msgs::msg::CameraInfo>::SharedPtr left_info_publisher_;
  rclcpp::Publisher<sensor_msgs::msg::CameraInfo>::SharedPtr right_info_publisher_;
  rclcpp::Publisher<sensor_msgs::msg::CompressedImage>::SharedPtr compressed_publisher_;
  Clock::time_point stats_started_at_;
  std::uint64_t published_frames_ = 0;
  std::uint64_t stats_interval_ = 60;
  double read_ms_ = 0.0;
  double decode_ms_ = 0.0;
  double publish_ms_ = 0.0;
};

}  // namespace camera_test

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  try {
    auto node = std::make_shared<camera_test::V4l2Stereo>();
    while (rclcpp::ok()) {
      node->capture_once();
    }
  } catch (const std::exception & error) {
    RCLCPP_FATAL(rclcpp::get_logger("v4l2_stereo"), "%s", error.what());
    rclcpp::shutdown();
    return EXIT_FAILURE;
  }
  rclcpp::shutdown();
  return EXIT_SUCCESS;
}
