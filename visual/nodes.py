"""Block labels, editable fields and structural rules shared by the model and GUI."""
from .model import Node

FOUNDATION_BLOCKS = {
    'Procedure': ('PROC', '#374151', {'name': 'main', 'parameters': ''}),
    'SequentialProcess': ('SEQ', '#1d4ed8', {}),
    'ParallelProcess': ('PAR', '#6d28d9', {}),
    'VariableDeclaration': ('VAR', '#475569', {'name': 'x', 'type': 'INT'}),
    'ChannelDeclaration': ('CHAN', '#a21caf', {'name': 'c', 'type': 'INT'}),
    'Assignment': ('ASSIGN', '#475569', {'target': 'x', 'value': '0'}),
    'ChannelOutput': ('SEND', '#166534', {'channel': 'c', 'value': 'x'}),
    'ChannelInput': ('RECEIVE', '#92400e', {'channel': 'c', 'variable': 'x'}),
    'SkipProcess': ('SKIP', '#64748b', {}),
}
REPLICATORS = {'ReplicatedSequence': 'SEQ', 'ReplicatedParallel': 'PAR',
               'ReplicatedAlternation': 'ALT', 'ReplicatedConditional': 'IF'}
ADVANCED_BLOCKS = {
    'Conditional': ('IF', '#115e59', {}),
    'Choice': ('IF choice', '#115e59', {'condition': 'TRUE'}),
    'WhileLoop': ('WHILE', '#115e59', {'condition': 'FALSE'}),
    'Alternation': ('ALT', '#9a3412', {}),
    'Alternative': ('ALT alternative', '#9a3412', {}),
    'ChannelGuard': ('Channel input guard', '#9a3412',
                     {'condition': '', 'channel': 'c', 'variable': 'x'}),
    'SkipGuard': ('BOOL & SKIP guard', '#9a3412', {'condition': 'TRUE'}),
    'TimerDeclaration': ('TIMER', '#075985', {'name': 'clock'}),
    'TimerRead': ('TIMER read', '#075985', {'timer': 'clock', 'variable': 'stamp'}),
    'TimerWait': ('TIMER AFTER', '#075985', {'timer': 'clock', 'deadline': '(stamp PLUS 100)'}),
    'TimerAfterGuard': ('TIMER AFTER guard', '#9a3412',
                        {'condition': '', 'timer': 'clock', 'deadline': '(stamp PLUS 100)'}),
    'TimerReadGuard': ('TIMER read guard', '#9a3412',
                       {'condition': '', 'timer': 'clock', 'variable': 'stamp'}),
    **{kind: (f'{keyword} replicator', '#6d28d9', {'index': 'i', 'start': '0', 'count': '3'})
       for kind, keyword in REPLICATORS.items()},
    'VariableArray': ('VAR array', '#475569', {'name': 'values', 'type': 'INT', 'length': '3'}),
    'ChannelArray': ('CHAN array', '#a21caf', {'name': 'c', 'type': 'INT', 'length': '3'}),
}
BLOCKS = FOUNDATION_BLOCKS | ADVANCED_BLOCKS
CHANNEL_DECLARATIONS = {'ChannelDeclaration', 'ChannelArray'}
ARRAYS = {'VariableArray', 'ChannelArray'}
DECLARATIONS = {'Declaration', 'VariableDeclaration', 'TimerDeclaration'} | CHANNEL_DECLARATIONS | ARRAYS
GUARDS = {'ChannelGuard', 'SkipGuard', 'TimerAfterGuard', 'TimerReadGuard'}
PROCESSES = set(BLOCKS) - DECLARATIONS - GUARDS - {'Procedure', 'Choice', 'Alternative'}
CONTAINERS = {
    'Program': {'Procedure'},
    'Procedure': DECLARATIONS | PROCESSES,
    'SequentialProcess': DECLARATIONS | PROCESSES,
    'ParallelProcess': DECLARATIONS | PROCESSES,
    'Conditional': {'Choice'},
    'Alternation': {'Alternative'},
    'Choice': PROCESSES,
    'Alternative': GUARDS | PROCESSES,
    'WhileLoop': PROCESSES,
    'ReplicatedSequence': PROCESSES,
    'ReplicatedParallel': PROCESSES,
    'ReplicatedAlternation': {'Alternative'},
    'ReplicatedConditional': {'Choice'},
}
SINGLE_CHILD = {'Choice': PROCESSES, 'WhileLoop': PROCESSES,
                'ReplicatedSequence': PROCESSES, 'ReplicatedParallel': PROCESSES,
                'ReplicatedAlternation': {'Alternative'}, 'ReplicatedConditional': {'Choice'}}


def block(kind, **properties):
    return Node(kind, BLOCKS[kind][2] | properties)
