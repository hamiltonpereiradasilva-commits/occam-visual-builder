"""Declarative Transputer configuration."""

TRANSPUTER_SCHEMA = {'Memory': (('NodeID', 'identifier', 'Node0'),
            ('BaseAddress', 'hex32', '0x80000000'),
            ('SizeBytes', 'integer', 4194304)),
 'Process': (('Procedure', 'identifier', ''),
             ('NodeID', 'identifier', 'Node0'),
             ('Priority', 'enum', 'LOW')),
 'TransputerTimer': (('NodeID', 'identifier', 'Node0'),
                     ('Priority', 'enum', 'LOW'),
                     ('Deadline', 'hex32', '0x00000000')),
 'Channel': (('Protocol', 'string', 'BYTE'),
             ('SourceProcess', 'identifier', ''),
             ('DestinationProcess', 'identifier', '')),
 'LinkUSB': (('DeviceID', 'string', ''),
             ('USBSerial', 'string', ''),
             ('Link0', 'string', ''),
             ('Link1', 'string', ''),
             ('LinkSpeedMbps', 'integer', 10)),
 'LinkMonitor': (('NodeID', 'identifier', ''), ('LinkIndex', 'integer', 0)),
 'CoreDebugger': (('NodeID', 'identifier', ''),)}

TRANSPUTER_READONLY = {'Memory': (),
 'Process': (),
 'TransputerTimer': (),
 'Channel': (),
 'LinkUSB': (('PhysicalLinks', 'readonly', 2),
             ('LogicVoltage', 'readonly', 3.3),
             ('Protocol', 'readonly', 'INMOS'),
             ('Status', 'readonly', 'UNBOUND'),
             ('BytesSent', 'readonly', None),
             ('BytesReceived', 'readonly', None)),
 'LinkMonitor': (),
 'CoreDebugger': ()}

TRANSPUTER_EVENTS = {'Memory': (),
 'Process': (),
 'TransputerTimer': (),
 'Channel': ('OnReceive', 'OnSend'),
 'LinkUSB': ('OnConnect', 'OnDisconnect', 'OnReceive', 'OnError'),
 'LinkMonitor': (),
 'CoreDebugger': ()}

import re

from rad.components.topology import BOOT_MODES, NETWORK_MODES, TOPOLOGY_READONLY, TOPOLOGY_SCHEMA


def validate(kind, properties):

    readonly = TOPOLOGY_READONLY if kind in TOPOLOGY_SCHEMA else TRANSPUTER_READONLY
    schema = TOPOLOGY_SCHEMA if kind in TOPOLOGY_SCHEMA else TRANSPUTER_SCHEMA

    for key, datatype, default in readonly[kind]:

        if key in properties:
            raise ValueError(
                f"{key}: read-only property"
            )

    for key, datatype, default in schema[kind]:

        if key not in properties:
            continue

        value = properties[key]

        if datatype == "integer":

            if type(value) is not int:
                raise ValueError(key)

            if not -(2**31) <= value <= 2**31 - 1:
                raise ValueError(key)

            if key in ("SizeBytes", "ClockMHz", "MemoryBytes", "SpeedMbps") and value <= 0:
                raise ValueError(f"{key}: valor deve ser positivo")

            if key in ("SourceLink", "DestinationLink", "LinkIndex") and not 0 <= value < 4:
                raise ValueError(key)

        elif datatype == "boolean":

            if type(value) is not bool:
                raise ValueError(key)

        elif datatype == "hex32":

            if not isinstance(value, str):
                raise ValueError(key)

            if not re.fullmatch(
                r"0[xX][0-9A-Fa-f]{1,8}", value
            ):
                raise ValueError(key)

        elif datatype == "enum":

            if key == "Priority":

                if value not in ("HIGH", "LOW"):
                    raise ValueError(key)

            elif key == "BootMode":
                if value not in BOOT_MODES:
                    raise ValueError("BootMode: use IMAGE, LINK ou PROJECT")

            elif key == "NetworkMode":
                if not isinstance(value, str) or value not in NETWORK_MODES:
                    raise ValueError("NetworkMode: use VIRTUAL ou PHYSICAL")

            elif value != default:

                raise ValueError(
                    f"{key}: enumeration not established"
                )

        elif datatype in (
            "string", "identifier", "color"
        ):

            if not isinstance(value, str):
                raise ValueError(key)

            if len(value) > 4096:
                raise ValueError(key)

            if kind in TOPOLOGY_SCHEMA and key == "NodeID" and not value:
                raise ValueError("NodeID: informe um identificador")

            if datatype == "identifier" and value:

                if not re.fullmatch(
                    r"[A-Za-z][A-Za-z0-9._]*", value
                ):
                    raise ValueError(key)

            if datatype == "color" and value:

                if not re.fullmatch(
                    r"#[0-9A-Fa-f]{6}", value
                ):
                    raise ValueError(key)

        else:

            raise ValueError((key, datatype))

    return None
