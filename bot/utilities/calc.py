"""Calculator: .calc, safe maths only."""
import ast
import html
import operator
from bot.core import ui
from bot.commands.registry import Command


def calculate(node):
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
           ast.USub: operator.neg, ast.UAdd: operator.pos}
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.UnaryOp):
        return ops[type(node.op)](calculate(node.operand))
    if isinstance(node, ast.BinOp):
        a, b = calculate(node.left), calculate(node.right)
        if isinstance(node.op, ast.Pow) and (abs(b) > 100 or abs(a) > 10 ** 6):
            raise ValueError('too big')
        if abs(a) > 10 ** 100 or abs(b) > 10 ** 100:
            raise ValueError('too big')
        return ops[type(node.op)](a, b)
    raise ValueError('not maths')


async def calc_cmd(ev):
    expr = ui.arg_of(ev).replace('×', '*').replace('÷', '/').replace('^', '**')[:100]
    try:
        result = calculate(ast.parse(expr, mode='eval').body)
    except ZeroDivisionError:
        return await ui.say(ev, ui.card('Failed', ['Cannot divide by zero']), 5)
    except Exception:
        return await ui.say(ev, ui.card('Usage', ['<code>.calc 25*4+10</code>']), 5)
    await ui.say(ev, ui.card('Calculator', [f'{html.escape(ui.arg_of(ev))} = <code>{result}</code>']))


COMMANDS = [
    Command(('calc',), calc_cmd, '.calc expression', 'safe maths, e.g. .calc 25*4+10', 'Utilities'),
]
