"""docker exec <container> python /srv/screenshot.py /work/screen.png"""
import json
import socket
import sys

with socket.socket(socket.AF_UNIX) as sock:
    sock.connect("/tmp/qmp.sock")
    stream = sock.makefile("rw")
    stream.readline()
    for command in ({"execute": "qmp_capabilities"},
                    {"execute": "screendump", "arguments": {"filename": sys.argv[1], "format": "png"}}):
        stream.write(json.dumps(command) + "\n")
        stream.flush()
        while True:
            reply = json.loads(stream.readline())
            if "event" not in reply:
                break
        if "error" in reply:
            sys.exit(reply["error"]["desc"])
