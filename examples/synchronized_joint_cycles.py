"""Run synchronized joint oscillations on URSim.

Joints 1 and 3 complete one cycle in four seconds. In the same interval,
joints 2 and 4 complete four cycles. Each move is a 15 degree peak-to-peak
cosine excursion, so every cycle begins and ends at the starting position
with zero velocity.
"""

import argparse
import math
import socket


def validate_pattern(duration_s: float, amplitude_deg: float) -> tuple[float, float]:
    if not math.isfinite(duration_s) or duration_s <= 0:
        raise ValueError("Duration must be finite and positive")
    if not math.isfinite(amplitude_deg) or not 0 < amplitude_deg <= 15:
        raise ValueError("Amplitude must be finite, positive, and no more than 15 degrees")
    return duration_s, math.radians(amplitude_deg) / 2


def build_script_body(*, duration_s: float, amplitude_deg: float, repeat: bool) -> str:
    duration_s, amplitude_rad = validate_pattern(duration_s, amplitude_deg)
    samples = 32
    segment_time = duration_s / samples
    commands = ["start_q = get_actual_joint_positions()"]
    for sample in range(1, samples + 1):
        phase = 2 * math.pi * sample / samples
        slow = repr(amplitude_rad * (1 - math.cos(phase)))
        fast = repr(amplitude_rad * (1 - math.cos(4 * phase)))
        commands.append(
            "movej([start_q[0] + "
            f"{slow}, start_q[1] + {fast}, start_q[2] + {slow}, "
            f"start_q[3] + {fast}, start_q[4], start_q[5]], "
            f"1.4, 1.05, {segment_time!r}, 0)"
        )
    pattern = "\n".join(commands)
    if repeat:
        return "while True:\n" + "\n".join(f"  {line}" for line in pattern.splitlines()) + "\nend\n"
    return pattern + "\n"


def build_urscript(*, duration_s: float = 4.0, amplitude_deg: float = 15.0, repeat: bool = True) -> str:
    """Build a standalone URScript for the synchronized joint-cycle demonstration."""
    body = build_script_body(
        duration_s=duration_s, amplitude_deg=amplitude_deg, repeat=repeat
    )
    indented_body = "\n".join(f"  {line}" for line in body.rstrip().splitlines())
    return f"""def synchronized_joint_cycles():
{indented_body}
end

synchronized_joint_cycles()
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--host", default="127.0.0.1", help="UR controller address")
    parser.add_argument("--sim", action="store_true", help="use URSim at 127.0.0.1")
    parser.add_argument(
        "--amplitude-deg",
        type=float,
        default=15.0,
        help="peak-to-peak travel for each moving joint (maximum 15, default %(default)s)",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=4.0,
        help="duration of one synchronized pattern in seconds (default %(default)s)",
    )
    parser.add_argument("--once", action="store_true", help="run the 4-second pattern once")
    parser.add_argument(
        "--execute", action="store_true", help="upload and execute the program on the controller"
    )
    parser.add_argument(
        "--print-script", action="store_true", help="print the generated URScript program"
    )
    parser.add_argument(
        "--stop", action="store_true", help="stop any running URSim program through Dashboard"
    )
    args = parser.parse_args()
    host = "127.0.0.1" if args.sim else args.host
    if args.stop:
        with socket.create_connection((host, 29999), timeout=5) as dashboard:
            dashboard.recv(1024)
            dashboard.sendall(b"stop\n")
            response = dashboard.recv(1024).decode().strip()
        print(f"Dashboard response: {response}")
        return

    try:
        script = build_urscript(
            duration_s=args.duration,
            amplitude_deg=args.amplitude_deg,
            repeat=False,
        )
        body = build_script_body(
            duration_s=args.duration,
            amplitude_deg=args.amplitude_deg,
            repeat=False,
        )
    except ValueError as error:
        parser.error(str(error))
    if args.print_script or not args.execute:
        print(script)
        if not args.execute:
            return

    print(
        "Starting synchronized cycles. Joints 1/3: 1 cycle; joints 2/4: 4 cycles. "
        "Press Ctrl+C in this terminal to halt continuous mode.",
        flush=True,
    )
    from rtde_control import RTDEControlInterface
    from rtde_receive import RTDEReceiveInterface

    receiver = RTDEReceiveInterface(host)
    try:
        start_q = receiver.getActualQ()
        if len(start_q) != 6:
            raise RuntimeError("Controller did not return all six joint positions")
    finally:
        receiver.disconnect()

    control = RTDEControlInterface(host)
    interrupted = False
    try:
        while True:
            if not control.sendCustomScriptFunction("synchronized_joint_cycles", body):
                raise RuntimeError("Controller did not complete the synchronized-cycle function")
            if args.once:
                break
    except KeyboardInterrupt:
        interrupted = True
        print("\nStopping synchronized cycles.")
    finally:
        try:
            control.stopScript()
        finally:
            control.disconnect()

    receiver = RTDEReceiveInterface(host)
    try:
        actual_q = receiver.getActualQ()
    finally:
        receiver.disconnect()
    max_error_deg = max(abs(actual - start) * 180 / math.pi for actual, start in zip(actual_q, start_q))
    if args.once and max_error_deg > 2:
        raise RuntimeError(
            f"Cycle ended {max_error_deg:.2f} degrees from its starting position"
        )
    state = "stopped" if interrupted else "complete"
    print(f"Synchronized cycles {state}. Final maximum joint error: {max_error_deg:.2f} degrees.")


if __name__ == "__main__":
    main()
