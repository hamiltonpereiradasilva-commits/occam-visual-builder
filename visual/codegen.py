"""Generate OCCAM and one-based inclusive source ranges from the visual document."""
from .expressions import parse_expression, parse_reference
from .nodes import ARRAYS, CHANNEL_DECLARATIONS, DECLARATIONS, GUARDS, REPLICATORS
from .validation import parameters, validate


def render_guard(node, expression):
    props = node.props
    if node.kind == 'SkipGuard':
        event = 'SKIP'
    elif node.kind == 'ChannelGuard':
        channel = parse_reference(props['channel']).render()
        event = f"{channel} ? {parse_reference(props['variable']).render()}"
    elif node.kind == 'TimerAfterGuard':
        event = f"{props['timer']} ? AFTER {expression('deadline', group_binary=True)}"
    else:
        event = f"{props['timer']} ? {parse_reference(props['variable']).render()}"
    condition = props.get('condition')
    return f"{expression('condition', group_binary=True)} & {event}" if condition else event


def generate(doc):
    byte_literals = set()
    errors = validate(doc, byte_literals=byte_literals)
    if errors:
        raise ValueError('; '.join(error['message'] for error in errors))
    lines = []
    mapping = {}
    hosted = doc.metadata.get('hostio', False)

    def emit(node, indent):
        start = len(lines) + 1
        props = node.props

        def line(text, extra=0):
            lines.append(' ' * (indent + extra) + text)

        def expression(field, group_binary=False):
            return parse_expression(props[field]).render(group_binary, node.id in byte_literals)

        kind = node.kind
        if kind == 'Program':
            if hosted:
                line('#INCLUDE "hostio.inc"')
            for child in node.children:
                emit(child, indent)
        elif kind == 'Procedure':
            host_entry = hosted and props['name'] == doc.root.props['entry']
            signatures = {'channel': 'CHAN OF ', 'value': 'VAL ', 'variable': ''}
            signature = ', '.join(f'{signatures[role]}{type_name} {name}'
                                  for name, type_name, role in parameters(props.get('parameters', '')))
            line(f"PROC {props['name']} ({'CHAN OF SP fs, ts' if host_entry else signature})")
            if host_entry:
                line('#USE "hostio.lib"', 2)
            declarations = [child for child in node.children if child.kind in DECLARATIONS]
            for child in declarations:
                emit(child, indent + 2)
            if host_entry:
                line('SEQ', 2)
                emit(node.children[-1], indent + 4)
                for name in doc.metadata.get('observe', []):
                    line(f'so.write.char (fs, ts, BYTE {parse_reference(name).render()})', 4)
                line('so.write.nl (fs, ts)', 4)
                line('so.exit (fs, ts, sps.success)', 4)
            else:
                emit(node.children[-1], indent + 2)
            line(':')
        elif kind in {'SequentialProcess', 'ParallelProcess'}:
            for child in node.children:
                if child.kind in DECLARATIONS:
                    emit(child, indent)
            line('SEQ' if kind == 'SequentialProcess' else 'PAR')
            for child in node.children:
                if child.kind not in DECLARATIONS:
                    emit(child, indent + 2)
        elif kind in DECLARATIONS:
            dimension = f"[{expression('length')}]" if kind in ARRAYS else ''
            prefix = 'CHAN OF ' if kind in CHANNEL_DECLARATIONS else ''
            type_name = 'TIMER' if kind == 'TimerDeclaration' else props['type']
            line(f"{dimension}{prefix}{type_name} {props['name']}:")
        elif kind == 'Assignment':
            line(f"{parse_reference(props['target']).render()} := {expression('value')}")
        elif kind == 'ChannelInput':
            line(f"{parse_reference(props['channel']).render()} ? {parse_reference(props['variable']).render()}")
        elif kind == 'ChannelOutput':
            line(f"{parse_reference(props['channel']).render()} ! {expression('value')}")
        elif kind == 'SkipProcess':
            line('SKIP')
        elif kind in {'Conditional', 'Alternation', 'WhileLoop', 'Choice'} or kind in REPLICATORS:
            if kind in REPLICATORS:
                base = expression('start', group_binary=True)
                count = expression('count', group_binary=True)
                line(f"{REPLICATORS[kind]} {props['index']} = {base} FOR {count}")
            elif kind == 'Conditional':
                line('IF')
            elif kind == 'Alternation':
                line('ALT')
            else:
                condition = expression('condition')
                line(f'WHILE {condition}' if kind == 'WhileLoop' else condition)
            for child in node.children:
                emit(child, indent + 2)
        elif kind == 'Alternative':
            guard, process = node.children
            emit(guard, indent)
            emit(process, indent + 2)
        elif kind in GUARDS:
            line(render_guard(node, expression))
        elif kind == 'TimerRead':
            line(f"{props['timer']} ? {parse_reference(props['variable']).render()}")
        elif kind == 'TimerWait':
            line(f"{props['timer']} ? AFTER {expression('deadline', group_binary=True)}")
        mapping[node.id] = [start, len(lines)]

    emit(doc.root, 0)
    return '\n'.join(lines) + '\n', mapping
