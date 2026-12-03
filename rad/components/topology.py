"""Design-time schema for the OVCL topology components."""

from collections import Counter
import re

NODE_KINDS = ("T425", "T805", "T800")

NODE_FIELDS = (
    ("NodeID", "identifier", "Node0"),
    ("ClockMHz", "integer", 20),
    ("MemoryBytes", "integer", 4194304),
    *((f"Link{index}", "string", "") for index in range(4)),
    ("BootSource", "string", ""),
    ("RuntimeTarget", "string", ""),
)

TOPOLOGY_SCHEMA = {
    **dict.fromkeys(NODE_KINDS, NODE_FIELDS),
    "Link": (
        ("SourceNode", "identifier", ""),
        ("SourceLink", "integer", 0),
        ("DestinationNode", "identifier", ""),
        ("DestinationLink", "integer", 0),
        ("SpeedMbps", "integer", 10),
    ),
    "TransputerNetwork": (
        ("Topology", "enum", "CUSTOM"),
        ("BootNode", "identifier", "Node0"),
        ("ConfigurationFile", "string", ""),
    ),
    "C004Switch": (
        ("DeviceID", "string", ""),
        ("ConfigurationLink", "string", ""),
    ),
}

TOPOLOGY_READONLY = {
    **{
        kind: (
            ("ProcessorType", "readonly", kind),
            ("LinkCount", "readonly", 4),
            ("Status", "readonly", "UNBOUND"),
        )
        for kind in NODE_KINDS
    },
    "Link": (
        ("Status", "readonly", "UNBOUND"),
        ("TXCount", "readonly", None),
        ("RXCount", "readonly", None),
        ("ACKCount", "readonly", None),
    ),
    "TransputerNetwork": (
        ("NodeCount", "readonly", None),
        ("Status", "readonly", "UNBOUND"),
    ),
    "C004Switch": (
        ("PortCount", "readonly", 32),
        ("Status", "readonly", "UNBOUND"),
    ),
}

NODE_REFERENCES = {
    "Link": ("SourceNode", "DestinationNode"),
    "TransputerNetwork": ("BootNode",),
    "Memory": ("NodeID",),
    "Process": ("NodeID",),
    "TransputerTimer": ("NodeID",),
}


def next_node_id(used):
    index = 0
    while f"Node{index}" in used:
        index += 1
    return f"Node{index}"


def topology_summary(components):
    """Return the topology and inconsistencies in an editable draft."""
    nodes = [obj for obj in components if obj["kind"] in NODE_KINDS]
    node_ids = Counter(obj["properties"]["NodeID"] for obj in nodes)
    lines = [
        f"{obj['properties']['NodeID']}  ({obj['kind']})"
        for obj in nodes
    ]
    problems = [f"Identificador duplicado: {key}" for key in node_ids if node_ids[key] > 1]
    occupied = {}

    for obj in components:
        kind, name, props = obj["kind"], obj["name"], obj["properties"]
        if kind == "Link":
            endpoints = (
                (props["SourceNode"], props["SourceLink"]),
                (props["DestinationNode"], props["DestinationLink"]),
            )
            left, right = (f"{node or '—'}:{port}" for node, port in endpoints)
            lines.append(f"{name}  {left} ↔ {right}")
            if endpoints[0] == endpoints[1] and endpoints[0][0]:
                problems.append(f"{name}: as duas pontas usam a mesma porta.")
            for node, port in dict.fromkeys(endpoints):
                if node_ids[node] != 1:
                    continue
                if (node, port) in occupied:
                    problems.append(f"{name}: {node}:{port} já pertence a {occupied[node, port]}.")
                else:
                    occupied[node, port] = name
        elif kind == "TransputerNetwork":
            lines.append(f"{name}  Inicialização: {props['BootNode'] or '—'}")
        elif kind == "C004Switch":
            lines.append(f"{name}  C004 · {props['DeviceID'] or '—'}")

        for field in NODE_REFERENCES.get(kind, ()):
            target = props[field]
            if not target:
                problems.append(f"{name}: preencha {field}.")
            elif node_ids[target] == 0:
                problems.append(f"{name}: {field} referencia o nó inexistente {target}.")

    return lines, problems


def generate_host_pgm(components, template, module, entry):
    """Render the existing single-processor HOSTIO configuration."""
    _, problems = topology_summary(components)
    if problems:
        raise ValueError("\n".join(problems))
    nodes = [item for item in components if item["kind"] in NODE_KINDS]
    networks = [item for item in components if item["kind"] == "TransputerNetwork"]
    if len(nodes) != 1 or nodes[0]["kind"] != "T425" or len(networks) != 1:
        raise ValueError("A geração HOSTIO requer um T425 e uma TransputerNetwork.")
    if any(item["kind"] in {"Link", "C004Switch", "LinkUSB", "Memory", "Process",
                            "TransputerTimer"} for item in components):
        raise ValueError("Use um PGM existente para componentes que exigem configuração adicional.")
    node = nodes[0]["properties"]
    network = networks[0]["properties"]
    if (network["Topology"] != "CUSTOM" or node["ClockMHz"] != 20
            or any(node[field] for field in ("BootSource", "RuntimeTarget",
                                              "Link0", "Link1", "Link2", "Link3"))):
        raise ValueError("A geração HOSTIO requer os parâmetros de inicialização padrão.")
    node_id = node["NodeID"]
    for name in (node_id, entry):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z0-9]+)*", name):
            raise ValueError(f"Identificador OCCAM inválido: {name}")
    reserved = {"application", "hostlink", "example", "k", "m", "fs", "ts"}
    if node_id.lower() in reserved:
        raise ValueError(f"Identificador reservado na configuração HOSTIO: {node_id}")
    memory = node["MemoryBytes"]
    if type(memory) is not int or memory <= 0:
        raise ValueError("MemoryBytes precisa ser um inteiro positivo.")
    # The homologated OCCONF recipe uses T414 in the PGM for this simulator.
    replacements = {
        "test.bed.p": node_id,
        '2 * m': str(memory),
        '#USE "hello.cah"': f'#USE "{module}.cah"',
        "hello ( fs, ts )": f"{entry} ( fs, ts )",
    }
    pattern = "|".join(re.escape(key) for key in replacements)
    return re.sub(pattern, lambda match: replacements[match.group()], template)
