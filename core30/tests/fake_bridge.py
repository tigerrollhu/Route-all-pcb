"""One offline transport probe. Never contacts a model or executes an action."""

import json
import sys


MODEL = "core30-offline-demo"


def main():
    request = json.load(sys.stdin.buffer)
    if request["model"] != MODEL or request["reasoning"] != "default":
        return 2
    if any(message["role"] == "assistant" for message in request["messages"]):
        return 3  # Refuse a second turn if accidentally used for a whole run.
    action = {"action": "python", "purpose": "offline transport probe",
              "argument": "print('core30 offline')", "timeout_s": 5}
    print(json.dumps({"model": MODEL, "text": json.dumps(action), "usage": {}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
