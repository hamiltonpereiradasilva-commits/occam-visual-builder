from rad.components.additional_properties import (
    SCHEMA as ADDITIONAL_SCHEMA,
    ADDITIONAL_EVENTS,
)
from rad.components.topology import NODE_KINDS, TOPOLOGY_READONLY, TOPOLOGY_SCHEMA
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class ComponentSpec:
    name: str
    category: str
    kind: str
    description: str
    properties: tuple
    events: tuple
    backend: str


CATEGORIES = {
    "Standard": """
        Form Button Label Edit Memo ListBox
        ComboBox CheckBox RadioButton Panel
        GroupBox Image
    """.split(),

    "Additional": """
        Gauge TrackBar ProgressBar Chart StringGrid
        TreeView ListView PageControl ScrollBox
        Calendar Clock LED
    """.split(),

    "Dialogs": """
        OpenDialog SaveDialog ColorDialog
        FontDialog MessageDialog PrintDialog
    """.split(),

    "System": """
        Timer FileStream Directory MemoryStream
        Console Storage
    """.split(),

    "Transputer": """
        T425 T805 T800 Memory Process
        TransputerTimer Channel Link LinkUSB
        TransputerNetwork LinkMonitor CoreDebugger
    """.split(),

    "Network": """
        NetworkDesigner Pipeline Mesh Ring Tree
        Router C004Switch NodeMonitor TrafficMonitor
    """.split(),

    "Data Access": """
        DataSet DataGrid CSVFile JSONFile
        SDCard USBStorage
    """.split(),

    "Interprocess": """
        ChannelPair FIFO EventSource EventSink
        Multiplexer Demultiplexer Synchronizer Timeout
    """.split(),
}


VISUAL_PROPERTIES = (
    ("Name", "identifier", ""),
    ("Caption", "string", ""),
    ("Left", "integer", 0),
    ("Top", "integer", 0),
    ("Width", "integer", 120),
    ("Height", "integer", 32),
    ("Enabled", "boolean", True),
    ("Visible", "boolean", True),
    ("Color", "color", ""),
    ("FontName", "string", "Helvetica Neue"),
    ("FontSize", "integer", 12),
    ("FontBold", "boolean", False),
)


SPECIAL = {
    "TrackBar": (
        ("Minimum", "integer", 0),
        ("Maximum", "integer", 100),
        ("Position", "integer", 50),
        ("Orientation", "enum", "Horizontal"),
        ("Frequency", "integer", 10),
    ),

    "Button": (
        ("Default", "boolean", False),
        ("Cancel", "boolean", False),
    ),

    "Edit": (
        ("Text", "string", ""),
        ("ReadOnly", "boolean", False),
        ("MaxLength", "integer", 255),
    ),

    "CheckBox": (
        ("Checked", "boolean", False),
    ),

    "RadioButton": (
        ("Checked", "boolean", False),
        ("Group", "identifier", "Group1"),
    ),

    "ProgressBar": (
        ("Minimum", "integer", 0),
        ("Maximum", "integer", 100),
        ("Position", "integer", 0),
    ),

    "Gauge": (
        ("Minimum", "integer", 0),
        ("Maximum", "integer", 100),
        ("Value", "integer", 0),
    ),

    "LED": (
        ("Active", "boolean", False),
        ("ActiveColor", "color", "#22c55e"),
        ("InactiveColor", "color", "#64748b"),
    ),

    "Timer": (
        ("IntervalMs", "integer", 1000),
        ("Enabled", "boolean", False),
    ),

    "Memory": (
        ("NodeID", "identifier", "Node0"),
        ("BaseAddress", "hex32", "0x80000000"),
        ("SizeBytes", "integer", 4194304),
    ),

    "Process": (
        ("Procedure", "identifier", ""),
        ("NodeID", "identifier", "Node0"),
        ("Priority", "enum", "LOW"),
    ),

    "Channel": (
        ("Protocol", "string", "BYTE"),
        ("SourceProcess", "identifier", ""),
        ("DestinationProcess", "identifier", ""),
    ),

    "LinkUSB": (
        ("DeviceID", "string", ""),
        ("USBSerial", "string", ""),
        ("PhysicalLinks", "readonly", 2),
        ("LogicVoltage", "readonly", 3.3),
        ("Protocol", "readonly", "INMOS"),
        ("Link0", "string", ""),
        ("Link1", "string", ""),
        ("LinkSpeedMbps", "integer", 10),
        ("Status", "readonly", "UNBOUND"),
        ("BytesSent", "readonly", None),
        ("BytesReceived", "readonly", None),
    ),

    "TransputerTimer": (
        ("NodeID", "identifier", "Node0"),
        ("Priority", "enum", "LOW"),
        ("Deadline", "hex32", "0x00000000"),
    ),

    "SDCard": (
        ("DeviceID", "string", ""),
        ("MountPoint", "string", ""),
        ("ReadOnly", "boolean", True),
        ("Status", "readonly", "UNBOUND"),
    ),

    "USBStorage": (
        ("DeviceID", "string", ""),
        ("MountPoint", "string", ""),
        ("ReadOnly", "boolean", True),
        ("Status", "readonly", "UNBOUND"),
    ),
}

# Merge additional properties without destroying
# the original public Transputer contract.
#
# The registry is descriptive. The additional schema
# is the editable and persistent configuration.

from rad.components.transputer_properties import (
    TRANSPUTER_SCHEMA as _TRANSPUTER_SCHEMA,
    TRANSPUTER_READONLY as _TRANSPUTER_READONLY,
)

for _kind, _entries in ADDITIONAL_SCHEMA.items():

    if _kind in TOPOLOGY_SCHEMA:
        continue

    if _kind in _TRANSPUTER_SCHEMA:

        # Keep the original order, types and values.
        # In particular, preserve hex32, enum and readonly.
        _original = SPECIAL.get(_kind, ())

        _merged = {
            entry[0]: entry
            for entry in _original
        }

        for _entry in _TRANSPUTER_SCHEMA[_kind]:
            _merged.setdefault(_entry[0], _entry)

        for _entry in _TRANSPUTER_READONLY[_kind]:
            _merged.setdefault(_entry[0], _entry)

        SPECIAL[_kind] = tuple(_merged.values())

    else:

        # Preserve the previously approved behavior.
        SPECIAL[_kind] = _entries


DESCRIPTIONS = {
    "T425": "INMOS T425 processing node",
    "T805": "INMOS T805 processing node",
    "T800": "INMOS T800 processing node",
    "LinkUSB": "USB interface with two INMOS links",
    "Link": "Physical INMOS link connection",
    "Channel": "OCCAM synchronous communication channel",
    "Process": "OCCAM concurrent process",
    "TransputerNetwork": "Multiprocessor topology",
    "C004Switch": "INMOS programmable link switch",
    "CoreDebugger": "Transputer architectural debugger",
    "LinkMonitor": "Physical link telemetry monitor",
    "NetworkDesigner": "Network topology design document",
}


EVENTS = {
    "TrackBar": ("OnChange", "OnScroll"),

    "Button": ("OnClick",),
    "Edit": ("OnChange", "OnEnter", "OnExit"),
    "CheckBox": ("OnChange",),
    "RadioButton": ("OnChange",),
    "Timer": ("OnTimer",),
    "Channel": ("OnReceive", "OnSend"),
    "Link": ("OnReceive", "OnSend", "OnError"),
    "LinkUSB": (
        "OnConnect", "OnDisconnect",
        "OnReceive", "OnError"
    ),
}
EVENTS.update(ADDITIONAL_EVENTS)


def build_registry():

    result = {}

    for category, names in CATEGORIES.items():

        for name in names:

            if category in ("Standard", "Additional"):
                kind = "visual"

            elif category == "Network":
                kind = "topology"

            elif name in (
                "T425", "T805", "T800",
                "Link", "TransputerNetwork"
            ):
                kind = "topology"

            elif name in (
                "DataGrid", "LinkMonitor",
                "CoreDebugger", "Console"
            ):
                kind = "visual"

            else:
                kind = "nonvisual"

            properties = (
                VISUAL_PROPERTIES
                if kind == "visual"
                else (("Name", "identifier", ""),)
            )

            if name in NODE_KINDS:
                fields = TOPOLOGY_SCHEMA[name]
                processor, links, status = TOPOLOGY_READONLY[name]
                properties += (processor, *fields[:3], links, *fields[3:], status)

            elif name in TOPOLOGY_SCHEMA:
                properties += (*TOPOLOGY_SCHEMA[name], *TOPOLOGY_READONLY[name])

            properties += SPECIAL.get(name, ())

            result[name] = ComponentSpec(
                name=name,
                category=category,
                kind=kind,
                description=DESCRIPTIONS.get(name, name),
                properties=properties,
                events=EVENTS.get(name, ()),
                backend="UNBOUND",
            )

    return MappingProxyType(result)


REGISTRY = build_registry()
