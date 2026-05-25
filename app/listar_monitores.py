import mss

with mss.mss() as sct:
    print("Monitores detectados:")

    for i, monitor in enumerate(sct.monitors):
        print(f"Monitor {i}: {monitor}")