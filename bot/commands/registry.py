"""The command registry. Every feature module lists its commands once, as Command objects. This module
registers them with Telethon, and the .help guide is built from the same list, so the two cannot drift apart.

A Command answers to every name in `names` (the first is the main name, the rest are aliases). Names with a
space, such as 'c active', match the words in order."""
import re
from dataclasses import dataclass

from telethon import events

from bot.core import system, ui


@dataclass(frozen=True)
class Command:
    names: tuple                 # names[0] is the main name, the rest are aliases
    handler: object
    syntax: str                  # shown by .help, e.g. '.ban [user] [reason]'
    desc: str                    # one line, shown by .help
    section: str                 # the .help section it belongs to, e.g. 'Moderation'
    guide: str = ''              # one example, shown by .help <command>
    args: bool = True            # False: the command takes no words after its name
    anon: bool = True            # also answer to the owner's anonymous-admin posts in groups


@dataclass(frozen=True)
class Listener:
    """An event handler that is not a command, such as AFK auto-reply or Ghost Mode DM tracker."""
    handler: object
    kwargs: dict                 # arguments for event class (default events.NewMessage)
    event: object = None


ALL = []                         # every Command, in module order (set by collect)
ROUTES = {}                      # route name -> (handler, pattern body); runs a sticker's bound command


def body_of(name, args=True):
    """Regex body (without the leading dot) that matches one name and, optionally, its arguments."""
    body = r'\s+'.join(re.escape(word) for word in name.split())
    return body + (r'(?:\s+(.*))?' if args else '')


def _route_name(body):
    """A readable key for ROUTES, e.g. 'c\\s+today(?:...)' -> 'c today'."""
    return body.split('(?:')[0].replace(r'\s+', ' ')


def _pattern(body):
    return rf'(?is)^\.{body}$'


def collect(modules):
    """Gather Command and Listener objects from the feature modules, in the order given. Returns (commands, listeners)."""
    commands, listeners = [], []
    for module in modules:
        commands += list(getattr(module, 'COMMANDS', []))
        listeners += list(getattr(module, 'LISTENERS', []))
    ALL[:] = commands
    return commands, listeners


def find(name):
    """The Command that answers to this name (main name or alias), or None."""
    for cmd in ALL:
        if name in cmd.names:
            return cmd
    return None


def find_route(command):
    """(handler, match) for a whole typed command such as '.c active 5', or (None, None).

    The complete text is matched against each route, so '.c active' is found and '.c' alone is not."""
    for handler, body in ROUTES.values():
        match = re.match(rf'(?is)^\.{body}$', command)
        if match:
            return handler, match
    return None, None


def register(client, commands, listeners):
    for cmd in commands:
        for name in cmd.names:
            body = body_of(name, cmd.args)
            ROUTES[_route_name(body)] = (cmd.handler, body)
            client.add_event_handler(system.safe(cmd.handler),
                                     events.NewMessage(outgoing=True, pattern=_pattern(body)))
            if cmd.anon:
                client.add_event_handler(ui.anon(system.safe(cmd.handler)),
                                         events.NewMessage(incoming=True, pattern=_pattern(body)))
    for listener in listeners:
        ev_cls = listener.event or events.NewMessage
        client.add_event_handler(system.safe(listener.handler), ev_cls(**listener.kwargs))
