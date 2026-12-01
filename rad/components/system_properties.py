"""Declarative System component configuration.

No filesystem operations, timers, mounts,
subprocesses or runtime service execution.
"""

SCHEMA = {

    "Timer": (
        ("IntervalMs", "integer", 1000),
        ("Enabled", "boolean", False),
    ),

    "FileStream": (
        ("FileName", "string", ""),
        ("Mode", "string", "Read"),
        ("BufferSize", "integer", 4096),
    ),

    "Directory": (
        ("Path", "string", ""),
        ("Recursive", "boolean", False),
        ("Filter", "string", "*"),
    ),

    "MemoryStream": (
        ("InitialCapacity", "integer", 4096),
        ("MaxCapacity", "integer", 1048576),
    ),

    "Console": (
        ("ReadOnly", "boolean", True),
        ("WordWrap", "boolean", False),
        ("MaxLines", "integer", 1000),
    ),

    "Storage": (
        ("MountPoint", "string", ""),
        ("ReadOnly", "boolean", True),
        ("AutoMount", "boolean", False),
    ),
}

EVENTS = {

    "Timer": (
        "OnTimer",
    ),

    "FileStream": (
        "OnOpen",
        "OnClose",
        "OnRead",
        "OnWrite",
        "OnError",
    ),

    "Directory": (
        "OnChange",
        "OnError",
    ),

    "MemoryStream": (
        "OnRead",
        "OnWrite",
        "OnError",
    ),

    "Console": (
        "OnInput",
        "OnOutput",
        "OnClear",
    ),

    "Storage": (
        "OnMount",
        "OnUnmount",
        "OnError",
    ),
}


def defaults(kind):

    return {
        key: default
        for key, datatype, default
        in SCHEMA.get(kind, ())
    }


def validate(kind, properties):

    p = defaults(kind)

    for key in p:

        if key in properties:
            p[key] = properties[key]

    for key, datatype, default in SCHEMA[kind]:

        value = p[key]

        if datatype == "integer":

            if type(value) is not int:
                raise ValueError(key + ": integer required")

        elif datatype == "boolean":

            if type(value) is not bool:
                raise ValueError(key + ": boolean required")

        elif datatype == "string":

            if not isinstance(value, str):
                raise ValueError(key + ": string required")

            if len(value) > 4096 or "\x00" in value:
                raise ValueError(key + ": invalid string")

    def require_range(key, minimum, maximum):

        if not minimum <= p[key] <= maximum:

            raise ValueError(
                key + ": value outside permitted range"
            )

    if kind == "Timer":

        require_range("IntervalMs", 1, 2147483647)

    elif kind == "FileStream":

        if p["Mode"] not in (
            "Read",
            "Write",
            "ReadWrite",
            "Append",
        ):
            raise ValueError("Invalid FileStream Mode")

        require_range("BufferSize", 1, 16777216)

    elif kind == "MemoryStream":

        require_range(
            "InitialCapacity", 0, 2147483647
        )

        require_range(
            "MaxCapacity", 1, 2147483647
        )

        if p["InitialCapacity"] > p["MaxCapacity"]:

            raise ValueError(
                "InitialCapacity exceeds MaxCapacity"
            )

    elif kind == "Console":

        require_range("MaxLines", 1, 1000000)


def apply(kind, control, properties):

    # Nonvisual configuration never starts services.

    if kind != "Console":
        return

    from PySide6.QtWidgets import QPlainTextEdit

    p = defaults(kind)
    p.update(properties)

    # The Designer remains noninteractive regardless
    # of the configured runtime ReadOnly value.

    control.setReadOnly(True)

    mode = (
        QPlainTextEdit.LineWrapMode.WidgetWidth
        if p["WordWrap"]
        else QPlainTextEdit.LineWrapMode.NoWrap
    )

    control.setLineWrapMode(mode)

    control.document().setMaximumBlockCount(
        p["MaxLines"]
    )
