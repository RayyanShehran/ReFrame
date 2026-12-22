import pytest

import pacing_analysis as pacing

np = pytest.importorskip("numpy")


def picture(seed, detail=1.0):
    """A textured 96x96 gray shot; less `detail` is a softer, more out-of-focus one."""
    blocks = np.random.default_rng(seed).uniform(60, 190, (24, 24))
    return (np.kron(blocks, np.ones((4, 4))) - 125) * detail + 125


def smear(frame, sigma, axis):
    reach = int(4 * sigma) + 1
    kernel = np.exp(-(np.arange(-reach, reach + 1) ** 2) / (2 * sigma**2))
    return np.apply_along_axis(
        lambda line: np.convolve(np.pad(line, reach, mode="edge"), kernel / kernel.sum(), "valid"),
        axis,
        frame,
    )


def clip(*frames):
    return np.stack(frames).astype(np.float32)


A, B = picture(1), picture(2)
BLURRED_A, BLURRED_B = smear(A, 2, 0), smear(B, 2, 0)
SHARP = clip(*[A] * 10, *[B] * 10)


def across(before, after, a=BLURRED_A, b=BLURRED_B, length=10):
    """`length` frames of each shot around a cut, with this many blurred ones on each side."""
    return clip(*[A] * (length - before), *[a] * before, *[b] * after, *[B] * (length - after))


@pytest.mark.parametrize("before, after", [(2, 1), (1, 2), (3, 4)])
def test_a_vertical_blur_across_a_cut_is_measured(before, after):
    [event] = pacing.blurs(np, across(before, after), [10])
    assert (event.cut_frame, event.before, event.after) == (10, before, after)
    # Sigma 2 on a 96 px wide picture is 15 px at 720.
    assert event.strength == pytest.approx(15, abs=1)


def test_a_double_detection_of_one_cut_gives_one_blur():
    assert [e.cut_frame for e in pacing.blurs(np, across(1, 2), [10, 11])] == [10]


def test_the_blur_must_be_at_a_detected_cut_and_on_both_sides():
    frames = across(2, 1)
    assert pacing.blurs(np, frames, []) == []
    assert pacing.blurs(np, frames, [15]) == []
    assert pacing.blurs(np, across(2, 0), [10]) == []
    assert pacing.blurs(np, across(0, 2), [10]) == []


def test_hard_cuts_fast_motion_and_soft_shots_are_not_blurs():
    assert pacing.blurs(np, SHARP, [10]) == []
    # A camera sweeping 12% of the picture per frame through the cut stays as sharp throughout.
    moving = clip(*[np.roll(A if i < 10 else B, 12 * i, axis=1) for i in range(20)])
    assert pacing.blurs(np, moving, [10]) == []
    # Whole shots that are out of focus are as soft away from the cut as at it.
    soft = [smear(smear(shot, 2, 0), 2, 1) for shot in (A, B)]
    assert pacing.blurs(np, clip(*[soft[0]] * 10, *[soft[1]] * 10), [10]) == []
    # A soft shot next to a sharp one is judged against itself.
    assert pacing.blurs(np, clip(*[soft[0]] * 10, *[B] * 10), [10]) == []


def test_even_and_horizontal_blurs_washes_and_captions_are_not_vertical_blurs():
    for change in (
        lambda shot: smear(smear(shot, 2, 0), 2, 1),  # Even.
        lambda shot: smear(shot, 2, 1),  # Horizontal.
        lambda shot: smear(shot, 2, 0) * 0.1 + 200,  # A light leak (third 360).
    ):
        assert pacing.blurs(np, across(2, 1, change(A), change(B)), [10]) == []
    # A sharp caption missing on the frames at the cut (printed 466): most tiles do not change.
    soft = [smear(smear(shot, 2, 0), 2, 1) for shot in (A, B)]
    titled = [shot.copy() for shot in soft]
    for shot in titled:
        shot[72:84, 24:72] = np.random.default_rng(3).choice([0, 255], (12, 48))
    frames = clip(*[titled[0]] * 8, *[soft[0]] * 2, soft[1], *[titled[1]] * 9)
    assert pacing.blurs(np, frames, [10]) == []


def test_a_shake_is_vertical_with_one_sideways_frame_and_mixed_with_two():
    # Both have 1 blurred frame before the cut and 1 the blur test sees after it.
    sideways = smear(B, 2, 1)
    shake = clip(*[A] * 9, BLURRED_A, BLURRED_B, *[B] * 9)
    assert len(pacing.blurs(np, shake, [10])) == 1
    shake[8] = smear(A, 2, 1)
    assert len(pacing.blurs(np, shake, [10])) == 1
    shake[12] = sideways
    assert pacing.blurs(np, shake, [10]) == []


@pytest.mark.parametrize("before, after", [(2, 1), (1, 2), (1, 1), (2, 2)])
def test_a_cut_hidden_by_a_short_blur_is_found_on_its_frame(before, after):
    assert pacing.hidden_cuts(np, across(before, after), []) == [10]


@pytest.mark.parametrize("before, after, found", [(1, 4, [20]), (2, 4, [20]), (3, 4, [])])
def test_a_long_blur_hides_a_cut_up_to_the_limit(before, after, found):
    assert before + after <= pacing.HIDDEN_FRAMES or not found
    assert pacing.hidden_cuts(np, across(before, after, length=20), []) == found


def test_a_blur_inside_one_shot_is_not_a_cut():
    # A blur alone is never enough, whether the shot is still or the camera moves.
    assert pacing.hidden_cuts(np, across(2, 1, b=BLURRED_A)[:11], []) == []
    for speed in (0, 3, 9):
        shot = [np.roll(A, speed * i, axis=1) for i in range(24)]
        blurred = [smear(f, 2, 0) if 10 <= i < 13 else f for i, f in enumerate(shot)]
        assert pacing.hidden_cuts(np, clip(*blurred), []) == []


def test_a_fast_pan_a_hard_cut_and_a_flash_add_no_hidden_cut():
    pan = clip(*[np.roll(A, 12 * i, axis=1) for i in range(20)])
    assert pacing.hidden_cuts(np, pan, []) == []
    # So fast that every frame is new: the change across a blur is no larger than around it.
    whip = [picture(seed) for seed in range(20)]
    whip = [smear(f, 2, 0) if 9 <= i < 12 else f for i, f in enumerate(whip)]
    assert pacing.hidden_cuts(np, clip(*whip), []) == []
    assert pacing.hidden_cuts(np, SHARP, []) == []
    flash = clip(*[A] * 10, *[np.full_like(A, 250)] * 3, *[B] * 10)
    assert pacing.hidden_cuts(np, flash, []) == []


def test_hidden_cuts_leave_known_cuts_and_flashes_alone():
    frames = across(2, 1)
    assert pacing.hidden_cuts(np, frames, [10]) == []
    assert pacing.hidden_cuts(np, frames, [12]) == []  # The same cut, detected 2 frames late.
    event = pacing.FlashEvent(start_frame=9, frames=2, type="white", peak=250)
    assert pacing.hidden_cuts(np, frames, [], [event]) == []
    with pytest.raises(TimeoutError):
        pacing.hidden_cuts(np, frames, [], deadline=0)


@pytest.mark.parametrize("left, found", [(0.47, 1), (0.43, 0)])
def test_a_blur_keeps_enough_contrast(left, found):
    def faded(shot):
        blurred = smear(shot, 2, 0)
        return (blurred - 125) * left * shot.std() / blurred.std() + 125

    assert len(pacing.blurs(np, across(1, 2, faded(A), faded(B)), [10])) == found


def test_a_cut_detected_one_frame_early_moves_to_the_cut_inside_its_blur():
    frames = across(1, 3)
    assert pacing.centred_cuts(np, frames, [9], [9]) == [10]
    assert pacing.centred_cuts(np, frames, [11], [11]) == [10]
    assert pacing.centred_cuts(np, frames, [10], [10]) == [10]
    # Two frames off, no blur, another cut close by, or a flash: it stays.
    assert pacing.centred_cuts(np, frames, [8], [8]) == [8]
    assert pacing.centred_cuts(np, SHARP, [9], [9]) == [9]
    assert pacing.centred_cuts(np, frames, [9], [9, 12]) == [9]
    flash = pacing.FlashEvent(type="white", start_frame=8, frames=2, peak=230)
    assert pacing.centred_cuts(np, frames, [9], [9], [flash]) == [9]
    with pytest.raises(TimeoutError):
        pacing.centred_cuts(np, frames, [9], [9], deadline=0)


def test_a_flash_at_the_same_cut_wins():
    flash = pacing.FlashEvent(type="white", start_frame=8, frames=2, peak=230)
    assert len(pacing.blurs(np, across(2, 1), [10])) == 1
    assert pacing.blurs(np, across(2, 1), [10], [flash]) == []


def test_blurs_default_to_none_in_blueprints_saved_before_them():
    assert pacing.Blueprint.model_fields["blurs"].default_factory() == []
