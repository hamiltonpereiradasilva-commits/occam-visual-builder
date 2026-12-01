"""Visual JSON with a lossless R5.1 reader. Drafts may have validation errors."""
import hashlib
import json
import math
from pathlib import Path

from project.files import atomic_bytes
from .model import Node, Document
from .validation import validate

VERSION = 2


def pack(node, with_layout=True):
    data = {'id': node.id, 'type': node.kind, 'properties': node.props,
            'children': [pack(child, with_layout) for child in node.children]}
    if with_layout:
        data['layout'] = node.layout
    return data


def unpack(data, ids):
    if not isinstance(data, dict):
        raise ValueError('Invalid visual node.')
    kind, node_id = data.get('type'), data.get('id')
    props, children = data.get('properties', {}), data.get('children', [])
    layout = data.get('layout', {})
    if (not isinstance(kind, str) or not isinstance(node_id, str) or not node_id
            or node_id in ids or not isinstance(props, dict) or not isinstance(children, list)
            or not isinstance(layout, dict)):
        raise ValueError('Invalid visual node or duplicate ID.')
    for axis in ('x', 'y'):
        value = layout.get(axis, 0)
        if type(value) not in (float, int) or abs(value) > 1e8 or not math.isfinite(value):
            raise ValueError('Invalid visual coordinates.')
    ids.add(node_id)
    return Node(kind, props, [unpack(child, ids) for child in children], node_id, layout)


def dumps(doc):
    connections = {}
    validate(doc, connections)
    return json.dumps({'format': 'occam-visual-document', 'version': VERSION,
                       'metadata': doc.metadata, 'connections': connections,
                       'root': pack(doc.root)}, indent=2, sort_keys=True, allow_nan=False) + '\n'


def semantic_identity(doc):
    payload = {'root': pack(doc.root, with_layout=False),
               'hostio': doc.metadata.get('hostio', False), 'observe': doc.metadata.get('observe', [])}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def migrate_v1(data):
    """The v1 node, layout and connection fields retain their meaning in v2."""
    return data | {'version': VERSION}


def loads(content):
    data = json.loads(content)
    if (not isinstance(data, dict) or data.get('format') != 'occam-visual-document'
            or type(data.get('version')) is not int or data['version'] not in (1, VERSION)
            or not isinstance(data.get('metadata', {}), dict)):
        raise ValueError('Unsupported visual document.')
    if data['version'] == 1:
        data = migrate_v1(data)
    root = unpack(data.get('root'), set())
    if root.kind != 'Program':
        raise ValueError('The document root must be Program.')
    doc = Document(root, data.get('metadata', {}))
    if 'connections' in data:
        connections = {}
        validate(doc, connections)
        if connections != data['connections']:
            raise ValueError('The channel connections do not match the document scopes.')
    return doc


def save(doc, path):
    atomic_bytes(path, dumps(doc).encode('utf-8'))
    doc.path = str(Path(path).resolve())


def open_document(path):
    path = Path(path).resolve()
    doc = loads(path.read_text(encoding='utf-8'))
    doc.path = str(path)
    return doc
