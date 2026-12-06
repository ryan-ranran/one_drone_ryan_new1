import importlib.util
from pathlib import Path

module_path = Path(__file__).parents[1] / 'imu_impact' / 'controller.py'
spec = importlib.util.spec_from_file_location('imu_impact_controller',
                                               module_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
ImuImpactController = module.ImuImpactController


def controller():
    return ImuImpactController(
        impact_speed=.4, retreat_speed=.25, retreat_distance=.5,
        approach_timeout=8., retreat_timeout=5.,
        impact_acceleration_delta=3., impact_imu_hold=.05,
        min_approach_time=.2)


def test_impact_requires_imu_deviation_and_dwell():
    impact = controller()
    assert impact.start(0.)
    assert impact.step(.1, 4., True, (0., 0., 0.), True).state == 'APPROACH'
    approaching = impact.step(.21, 4., True, (0., 0., 0.), True)
    assert approaching.state == 'APPROACH'
    retreat = impact.step(.27, 4., True, (.01, 0., 0.), True)
    assert retreat.state == 'RETREAT'
    assert retreat.velocity == (-.25, 0., 0.)


def test_imu_loss_stops_forward_motion_without_confirming_impact():
    impact = controller()
    impact.start(0.)
    result = impact.step(.3, 8., False, (0., 0., 0.), True)
    assert result.state == 'APPROACH'
    assert result.velocity == (0., 0., 0.)
    assert result.reason == 'WAITING_FOR_IMU'


def test_approach_timeout_finishes_without_retreat():
    impact = controller()
    impact.start(0.)
    result = impact.step(9., 0., True, (0., 0., 0.), True)
    assert result.state == 'DONE'
    assert result.reason == 'APPROACH_TIMEOUT'
    assert result.active is False


def test_retreat_stops_after_distance_limit():
    impact = controller()
    impact.start(0.)
    impact.step(.21, 4., True, (0., 0., 0.), True)
    impact.step(.27, 4., True, (0., 0., 0.), True)
    result = impact.step(.5, 0., True, (-.51, 0., 0.), True)
    assert result.state == 'DONE'
    assert result.reason == 'RETREAT_COMPLETE'
    assert result.velocity == (0., 0., 0.)


def test_retreat_odometry_loss_holds_and_times_out_boundedly():
    impact = controller()
    impact.start(0.)
    impact.step(.21, 4., True, (0., 0., 0.), True)
    impact.step(.27, 4., True, (0., 0., 0.), True)
    holding = impact.step(.4, 0., True, None, False)
    assert holding.velocity == (0., 0., 0.)
    assert holding.reason == 'WAITING_FOR_RETREAT_ODOMETRY'
    timed_out = impact.step(5.3, 0., True, None, False)
    assert timed_out.reason == 'RETREAT_TIMEOUT'
    assert not timed_out.active
