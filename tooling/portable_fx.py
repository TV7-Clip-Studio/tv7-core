"""Small, deterministic post-production effects for portable previews."""

SOUND = {
    "footstep": "exp(-32*t)*(sin(2*PI*66*t)+0.15*sin(2*PI*222*t))/1.15",
    "metal_tick": "exp(-19*t)*(sin(2*PI*523*t)+0.4*sin(2*PI*1337*t))/1.4",
    "room_tone": "sin(PI*t/D)^2*(sin(2*PI*63*t)+0.35*sin(2*PI*108*t))/1.35",
    "impact": "exp(-24*t)*(sin(2*PI*85*t)+0.25*sin(2*PI*260*t))/1.25",
    "sweep": "sin(2*PI*(180*t+650*t*t))*sin(PI*t/D)^2",
    "chime": "exp(-9*t)*(sin(2*PI*784*t)+0.3*sin(2*PI*1176*t))/1.3",
}
PICTURE = {"frame": "0x9befff", "warm_frame": "0xffbc5a"}
AMOUNT_LIMITS = {**dict.fromkeys(SOUND, 30), **dict.fromkeys(PICTURE, 100),
                 "duck": 100, "pixel_punch": 100, "motion_trail": 100}


def validate_fx(plan, total, fields, integer):
    events = plan.get("fx", [])
    if not isinstance(events, list) or len(events) > 12:
        raise ValueError("Expected at most 12 effects")
    fps = plan["fps"]
    for event in events:
        fields(event, ("preset", "at", "frames", "amount"))
        preset = event["preset"]
        if not isinstance(preset, str) or preset not in AMOUNT_LIMITS:
            raise ValueError("Unknown FX preset")
        at = integer(event["at"], 0, total - 1)
        integer(event["frames"], 1, min(fps * 2, total - at))
        integer(event["amount"], 1, AMOUNT_LIMITS[preset])


def apply_fx(filters, events, fps, width, height):
    picture = [event for event in events if event["preset"] in PICTURE]
    sounds = [event for event in events if event["preset"] in SOUND]
    video, audio = "base_v", "base_a"
    for index, event in enumerate(picture):
        end = event["at"] + event["frames"] - 1
        color = PICTURE[event["preset"]]
        alpha = event["amount"] / 100
        target = f"picture{index}"
        filters.append(
            f"[{video}]drawbox=x=0:y=0:w=iw:h=ih:t=ih/90:"
            f"color={color}@{alpha}:enable='between(n,{event['at']},{end})'[{target}]"
        )
        video = target
    for index, event in enumerate(event for event in events if event["preset"] == "motion_trail"):
        start = event["at"]
        end = start + event["frames"] - 1
        strength = event["amount"] / 100
        target = f"trail{index}"
        # tmix fills its initial history and orders weights from oldest to newest.
        filters.extend([
            f"[{video}]split[trail_base{index}][trail_input{index}]",
            f"[trail_input{index}]"
            f"tmix=frames=3:weights='{strength / 4} {strength / 2} 1',"
            f"setpts=round(N/({fps}*TB))[trail_mix{index}]",
            f"[trail_base{index}][trail_mix{index}]overlay=shortest=1:"
            f"enable='between(n,{start},{end})'[{target}]",
        ])
        video = target
    for index, event in enumerate(event for event in events if event["preset"] == "pixel_punch"):
        first = event["at"]
        last = first + event["frames"] - 1
        target = f"punch{index}"
        # Scale the centered, chroma-aligned crop back to the canvas.
        crop = 1 - event["amount"] / 200
        filters.extend([
            f"[{video}]split[normal{index}][zoom{index}]",
            f"[zoom{index}]crop=trunc(iw*{crop}/2)*2:trunc(ih*{crop}/2)*2,"
            f"scale={width}:{height}:flags=neighbor[scaled{index}]",
            f"[normal{index}][scaled{index}]overlay="
            f"enable='between(n,{first},{last})'[{target}]",
        ])
        video = target
    for index, event in enumerate(event for event in events if event["preset"] == "duck"):
        start = round(event["at"] * 48000 / fps)
        end = round((event["at"] + event["frames"]) * 48000 / fps)
        ramp = min(960, (end - start) // 2)
        depth = event["amount"] / 100
        gain = f"1-{depth}*max(0,min(1,min((n-{start})/{ramp},({end}-n)/{ramp})))"
        target = f"duck{index}"
        filters.append(
            f"[{audio}]aeval='val(0)*({gain})|val(1)*({gain})':c=same,"
            f"aformat=channel_layouts=stereo[{target}]"
        )
        audio = target
    for index, event in enumerate(sounds):
        length = event["frames"] / fps
        expression = SOUND[event["preset"]].replace("/D", f"/{length:.9f}")
        delay = round(event["at"] * 48000 / fps)
        volume = event["amount"] / 100
        filters.append(
            f"aevalsrc='{expression}':s=48000:d={length:.9f},"
            f"aformat=channel_layouts=stereo,volume={volume},adelay={delay}S:all=1[sound{index}]"
        )
    if sounds:
        labels = "".join(f"[sound{index}]" for index in range(len(sounds)))
        filters.append(f"[{audio}]volume=0.85[headroom]")
        filters.append(
            f"[headroom]{labels}amix=inputs={1 + len(sounds)}:duration=first:"
            "normalize=0,alimiter=limit=0.95:level=0:latency=1[mix]"
        )
        audio = "mix"
    return f"[{video}]", f"[{audio}]"
