"""Widget-independent semantic OCCAM visual document model."""
from dataclasses import dataclass, field
import uuid


@dataclass(eq=False)
class Node:
    kind: str
    props: dict = field(default_factory=dict)
    children: list = field(default_factory=list)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    layout: dict = field(default_factory=lambda: {'x': 0.0, 'y': 0.0})
    parent: 'Node | None' = field(default=None, repr=False)

    def __post_init__(self):
        children, self.children = self.children, []
        for child in children:
            self.add(child)

    def add(self, node, index=None):
        ancestor = self
        while ancestor is not None:
            if ancestor is node:
                raise ValueError('A node cannot contain itself or an ancestor.')
            ancestor = ancestor.parent
        if node.parent is not None:
            node.parent.remove(node)
        node.parent = self
        self.children.insert(len(self.children) if index is None else index, node)
        return node

    def remove(self, node):
        self.children.remove(node)
        node.parent = None

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()

    def scope(self):
        result = []
        node = self
        while node is not None:
            result.append(node.id)
            node = node.parent
        return tuple(reversed(result))


@dataclass
class Document:
    root: Node = field(default_factory=lambda: Node('Program', {'name': 'visual.program', 'entry': 'main'}))
    metadata: dict = field(default_factory=dict)
    path: str | None = None
