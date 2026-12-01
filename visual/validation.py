"""Validate the visual OCCAM subset. Original OC remains authoritative."""
from dataclasses import dataclass
import operator
import re

from .expressions import INTEGER, NAME, parse_expression, parse_reference
from .nodes import ARRAYS, CHANNEL_DECLARATIONS, CONTAINERS, DECLARATIONS, GUARDS, PROCESSES, REPLICATORS, SINGLE_CHILD

TYPES = {'INT', 'BYTE', 'BOOL'}
BOUNDS = {'INT': (-2147483648, 2147483647), 'BYTE': (0, 255)}
IDENT = re.compile(NAME)
RESERVED = set('''
    AFTER ALT AND ANY AT BOOL BYTE CHAN FALSE FOR FROM FUNCTION IF INT INT16 INT32
    INT64 IS MINUS MOSTNEG MOSTPOS NOT OF OR PAR PLACE PLUS PRI PROC PROTOCOL
    REAL32 REAL64 REM RESHAPES RESULT RETYPES ROUND SEQ SKIP STOP TIMER TO TRUE
    TRUNC TYPE VAL WHILE WORKSPACE
'''.split())
ADDITIONAL_RESERVED = set('ASM BITAND BITNOT BITOR CASE ELSE PLACED PORT PROCESSOR SIZE TIMES VALOF'.split())
PARAMETER = re.compile(rf'(VAL |CHAN OF )?(INT|BYTE|BOOL) ({NAME})')
COMPARISONS = {'=', '<>', '<', '>', '<=', '>='}
ARITHMETIC = {'+': operator.add, '-': operator.sub, '*': operator.mul}


@dataclass(frozen=True)
class Symbol:
    role: str
    type: str
    binding: str
    array: bool = False
    length: int | None = None


def identifier(value, *, legacy=False):
    return (isinstance(value, str) and bool(IDENT.fullmatch(value)) and value not in RESERVED
            and (legacy or value not in ADDITIONAL_RESERVED))


def parameters(value, *, legacy=False):
    if not value.strip():
        return []
    result = []
    for part in value.split(','):
        match = PARAMETER.fullmatch(part.strip())
        if not match or not identifier(match[3], legacy=legacy):
            raise ValueError('Use parameters such as VAL INT n, BYTE b, CHAN OF INT c.')
        mode, type_name, name = match.groups()
        result.append((name, type_name, {'VAL ': 'value', 'CHAN OF ': 'channel'}.get(mode, 'variable')))
    return result


def decimal(text):
    if INTEGER.fullmatch(text):
        digits = text.lstrip('-').lstrip('0') or '0'
        if len(digits) <= 10:
            return -int(digits) if text.startswith('-') else int(digits)
    return None


def constant_int(expression):
    """Fold basic integer arithmetic for dimensions, PAR counts and literal subscripts."""
    first = decimal(expression.first)
    if first is None or expression.operator is None:
        return first
    if expression.second is None:
        return None
    second = decimal(expression.second)
    if second is not None and expression.operator == 'PLUS':
        return (first + second + 0x80000000) % 0x100000000 - 0x80000000
    operation = ARITHMETIC.get(expression.operator)
    return operation(first, second) if second is not None and operation else None


def validate(doc, bindings=None, *, byte_literals=None):
    errors = []
    ids = set()
    bindings = {} if bindings is None else bindings

    def err(node, message):
        errors.append({'node_id': node.id, 'message': message})

    def compare(node, expected, actual):
        if expected and actual and expected != actual:
            err(node, f'Type mismatch: expected {expected}, got {actual}.')

    def reference(node, scope, text, role):
        ref = parse_reference(text)
        symbol = scope.get(ref.name) if ref else None
        valid_roles = {'channel': {'channel'}, 'timer': {'timer'},
                       'variable': {'variable', 'value'}, 'destination': {'variable', 'value'}}
        if not symbol or symbol.role not in valid_roles[role]:
            err(node, f'Undefined {role} in this scope: {text!r}')
            return None
        if role == 'destination' and symbol.role != 'variable':
            err(node, f'Read-only destination: {text!r}')
        if symbol.array != (ref.index is not None):
            message = 'requires an index' if symbol.array else 'is not an array'
            err(node, f'{ref.name} {message}.')
            return None
        if ref.index is not None:
            expression_type(node, scope, ref.index, 'INT')
            index = constant_int(ref.index)
            if index is not None and symbol.length is not None and not 0 <= index < symbol.length:
                err(node, f'Array index {index} is out of bounds for {ref.name}.')
        if role == 'channel':
            bindings[node.id] = symbol.binding
        return symbol.type

    def expression_type(node, scope, parsed, expected):
        operands = [parsed.first]
        if parsed.second is not None:
            operands.append(parsed.second)
        literal = 'number'
        types = []
        for item in operands:
            if INTEGER.fullmatch(item):
                types.append(literal)
            elif item in {'TRUE', 'FALSE'}:
                types.append('BOOL')
            else:
                types.append(reference(node, scope, item, 'variable'))
        if None in types:
            return
        known = set(types) - {literal}
        comparisons = parsed.operator in COMPARISONS
        operand_type = next(iter(known)) if len(known) == 1 else None
        if len(known) > 1:
            err(node, 'Expression operands must have compatible types.')
            return
        if operand_type is None:
            operand_type = expected if not comparisons and expected in BOUNDS else 'INT'
        if literal in types:
            if operand_type not in BOUNDS:
                err(node, 'Integer literals require a numeric type.')
            else:
                low, high = BOUNDS[operand_type]
                for item, item_type in zip(operands, types):
                    if item_type == literal:
                        value = decimal(item)
                        if value is None or not low <= value <= high:
                            err(node, f'Literal {item} is out of range for {operand_type}.')
        if parsed.operator in {'AND', 'OR', 'NOT'}:
            compare(node, 'BOOL', operand_type)
        elif parsed.operator and (not comparisons or parsed.operator not in {'=', '<>'}):
            if operand_type not in BOUNDS:
                err(node, 'This operator requires numeric operands.')
        compare(node, expected, 'BOOL' if comparisons else operand_type)
        if operand_type in BOUNDS and parsed.operator in ARITHMETIC and all(t == literal for t in types):
            result = constant_int(parsed)
            low, high = BOUNDS[operand_type]
            if result is not None and not low <= result <= high:
                err(node, f'Constant expression is out of range for {operand_type}.')
        return operand_type if literal in types else None

    def expression(node, scope, text, expected):
        parsed = parse_expression(text)
        if not parsed:
            err(node, 'Use a literal, a reference or a supported two-operand expression.')
        else:
            literal_type = expression_type(node, scope, parsed, expected)
            if byte_literals is not None and literal_type == 'BYTE':
                byte_literals.add(node.id)
        return parsed

    def structure(node):
        kind = node.kind
        children = [child.kind for child in node.children if child.kind not in DECLARATIONS]
        if kind in SINGLE_CHILD and (len(children) != 1 or children[0] not in SINGLE_CHILD[kind]):
            err(node, f'{kind} requires exactly one body.')
        if kind == 'Alternative' and (len(children) != 2 or children[0] not in GUARDS or children[1] not in PROCESSES):
            err(node, 'An ALT alternative requires one guard followed by one body process.')
        if kind in {'Conditional', 'Alternation'} and not children:
            err(node, f'{kind} requires at least one branch.')
        if kind == 'Procedure' and len(children) != 1:
            err(node, 'Procedure requires exactly one body process.')
        minimum = {'SequentialProcess': 1, 'ParallelProcess': 2}.get(kind)
        if minimum and len(children) < minimum:
            err(node, f'{kind} requires at least {minimum} processes.')

    def visit(node, parent, scope):
        if not isinstance(node.id, str) or not node.id or node.id in ids:
            err(node, 'Missing or duplicate node ID.')
            return
        ids.add(node.id)
        if node.parent is not parent:
            err(node, 'Invalid parent relationship.')
        if parent and node.kind not in CONTAINERS.get(parent.kind, ()):
            err(node, f'{node.kind} is not permitted inside {parent.kind}.')
        props = node.props
        if any(not isinstance(v, str) for v in props.values()):
            err(node, 'Node properties must be text.')
            return
        kind = node.kind
        name = props.get('name', '')
        locals_ = set()
        scope = dict(scope)

        def declare(declaration, name, symbol):
            if not identifier(name):
                err(declaration, f'Invalid OCCAM identifier: {name!r}')
                # Preserve existing bindings in v1 drafts that used a newly checked keyword.
                if not identifier(name, legacy=True):
                    return
            if name in locals_:
                err(declaration, f'Duplicate declaration: {name}')
            elif not isinstance(symbol.type, str) or symbol.type not in TYPES | {'TIMER'}:
                err(declaration, f'Unsupported type: {symbol.type!r}')
            elif symbol.type == 'TIMER' and symbol.role != 'timer':
                err(declaration, f'Unsupported type: {symbol.type!r}')
            else:
                locals_.add(name)
                scope[name] = symbol

        if kind == 'Program':
            if not name.strip():
                err(node, 'Enter a program name.')
            if type(doc.metadata.get('hostio', False)) is not bool:
                err(node, 'The HOSTIO entry flag must be boolean.')
            names = [child.props.get('name') for child in node.children if child.kind == 'Procedure']
            if props.get('entry') not in names:
                err(node, 'Select an existing entry procedure.')
            previous = []
            for child in node.children:
                if child.kind == 'Procedure':
                    if child.props.get('name') in previous:
                        err(child, 'Duplicate procedure name.')
                    previous.append(child.props.get('name'))
        if kind == 'Procedure':
            if not identifier(name):
                err(node, f'Invalid identifier: {name!r}')
            try:
                for param, type_name, role in parameters(props.get('parameters', ''), legacy=True):
                    declare(node, param, Symbol(role, type_name, f'{node.id}:{param}'))
            except ValueError as error:
                err(node, str(error))
            if name == doc.root.props.get('entry') and props.get('parameters') and doc.metadata.get('hostio'):
                err(node, 'Hosted entry parameters are provided by the HOSTIO profile.')

        structure(node)
        if kind in REPLICATORS:
            base = expression(node, scope, props.get('start'), 'INT')
            if kind == 'ReplicatedParallel' and base and constant_int(base) is None:
                err(node, 'The replicated PAR initial index must be constant.')
            count = expression(node, scope, props.get('count'), 'INT')
            if count:
                quantity = constant_int(count)
                if kind == 'ReplicatedParallel' and quantity is None:
                    err(node, 'The replicated PAR count must be constant.')
                if quantity is not None and not 0 <= quantity <= BOUNDS['INT'][1]:
                    err(node, 'The replication count must be a nonnegative INT.')
            declare(node, props.get('index'), Symbol('value', 'INT', node.id))
        if kind in {'Choice', 'WhileLoop', 'SkipGuard'} or kind in GUARDS and props.get('condition'):
            expression(node, scope, props.get('condition'), 'BOOL')

        if kind == 'Assignment':
            target = reference(node, scope, props.get('target'), 'destination')
            expression(node, scope, props.get('value'), target)
        elif kind == 'ChannelOutput':
            target = reference(node, scope, props.get('channel'), 'channel')
            expression(node, scope, props.get('value'), target)
        elif kind in {'ChannelInput', 'ChannelGuard'}:
            target = reference(node, scope, props.get('variable'), 'destination')
            compare(node, target, reference(node, scope, props.get('channel'), 'channel'))
        elif kind in {'TimerRead', 'TimerReadGuard', 'TimerWait', 'TimerAfterGuard'}:
            reference(node, scope, props.get('timer'), 'timer')
            if kind in {'TimerRead', 'TimerReadGuard'}:
                compare(node, 'INT', reference(node, scope, props.get('variable'), 'destination'))
            else:
                expression(node, scope, props.get('deadline'), 'INT')

        processes = 0
        for child in node.children:
            visit(child, node, scope)
            if child.kind not in DECLARATIONS:
                processes += 1
                continue
            if processes:
                err(child, 'Place declarations before the process or branches they scope.')
            is_array = child.kind in ARRAYS
            length = None
            if is_array:
                size = expression(child, scope, child.props.get('length'), 'INT')
                if size:
                    length = constant_int(size)
                    if length is None or not 0 < length <= BOUNDS['INT'][1]:
                        err(child, 'The array length must be a positive integer constant.')
            role = 'variable'
            type_name = child.props.get('type')
            if child.kind == 'TimerDeclaration':
                role, type_name = 'timer', 'TIMER'
            elif child.kind in CHANNEL_DECLARATIONS:
                role = 'channel'
            declare(child, child.props.get('name'), Symbol(role, type_name, child.id, is_array, length))

        if kind == 'Procedure' and name == doc.root.props.get('entry') and doc.metadata.get('hostio'):
            for host_name in ('fs', 'ts'):
                if host_name in locals_:
                    err(node, f'{host_name} is reserved by the HOSTIO profile.')
            observe = doc.metadata.get('observe', [])
            if not isinstance(observe, list) or any(not isinstance(item, str) for item in observe):
                err(node, 'Observations must be a list of entry variable names.')
            else:
                for item in observe:
                    compare(node, 'INT', reference(node, scope, item, 'variable'))

    if doc.root.kind != 'Program':
        err(doc.root, 'Root must be Program.')
    visit(doc.root, None, {})
    return errors
