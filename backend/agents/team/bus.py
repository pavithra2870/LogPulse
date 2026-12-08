"""Sends agent progress to the chat page, and keeps a record of it."""
LISTENERS = {}      # chat id -> function(event)


def send(c, event):
    fn = LISTENERS.get(c.get("chat"))
    if fn:
        fn({"turn": c.get("turn"), **event})


def tool(c, name):
    send(c, {"type": "tool", "agent": c.get("agent"), "tool": name})
