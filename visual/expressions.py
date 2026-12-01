"""Parse and render the scalar expression and array element subset."""
from dataclasses import dataclass
import re


NAME = r'[A-Za-z][A-Za-z0-9.]*'
INTEGER = re.compile(r'-?[0-9]+')
ATOM = rf'(?:-?[0-9]+|{NAME})'
OPERATOR = r'(?:<>|<=|>=|[+*=<>-]|\b(?:PLUS|AND|OR)\b)'
INDEX = rf'{ATOM}(?:[ \t]*{OPERATOR}[ \t]*{ATOM})?'
ELEMENT = rf'{NAME}(?:\[[ \t]*{INDEX}[ \t]*\])?'
REFERENCE = re.compile(rf'({NAME})(?:\[[ \t]*({INDEX})[ \t]*\])?')
OPERAND = rf'(?:-?[0-9]+|{ELEMENT})'
EXPRESSION = re.compile(rf'({OPERAND})(?:[ \t]*({OPERATOR})[ \t]*({OPERAND}))?')
NEGATION = re.compile(rf'NOT[ \t]+({OPERAND})')


@dataclass(frozen=True)
class Reference:
    name: str
    index: 'Expression | None' = None

    def render(self):
        return self.name if self.index is None else f'{self.name}[{self.index.render()}]'


@dataclass(frozen=True)
class Expression:
    first: str
    operator: str | None
    second: str | None
    grouped: bool

    def render(self, group_binary=False, byte_literals=False):
        def operand(text):
            reference = parse_reference(text)
            if reference:
                return reference.render()
            if byte_literals and INTEGER.fullmatch(text):
                return f'{text}(BYTE)'
            if self.operator and text.startswith('-'):
                return f'({text})'
            return text

        result = operand(self.first)
        if self.operator == 'NOT':
            result = f'NOT {result}'
        elif self.operator:
            result += f' {self.operator} {operand(self.second)}'
        return f'({result})' if self.grouped or group_binary and self.operator else result


def parse_reference(value):
    match = REFERENCE.fullmatch(value) if isinstance(value, str) and value == value.strip() else None
    if match:
        name, index = match.groups()
        return Reference(name, parse_expression(index) if index else None)
    return None


def parse_expression(value):
    if not isinstance(value, str) or '\n' in value or '\r' in value:
        return None
    value = value.strip()
    grouped = value.startswith('(') and value.endswith(')')
    if grouped:
        value = value[1:-1].strip()
    match = EXPRESSION.fullmatch(value)
    if match:
        return Expression(*match.groups(), grouped)
    match = NEGATION.fullmatch(value)
    return Expression(match[1], 'NOT', None, grouped) if match else None
