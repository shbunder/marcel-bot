"""What a model was sent of Marcel's own blocks: the introduction, a cut-off line, a job's note and the others.

The model library sends each of them as data in a frame of its own, `<pyai:data kind="marcel.job_note" ...>` up to
`</pyai:data>`, and before it one sentence in `<system>` that says what the frame is and who wrote it. The sentence
names the frame too, so a test that counts blocks counts frames here, never the opening tag in the whole text.
"""

from collections.abc import Sequence

from pydantic_ai.messages import ModelMessage


def framed(messages: Sequence[ModelMessage], kind: str) -> list[str]:
    """Every frame of this kind in what a model was sent, in their order, each from its opening tag to its closing
    one. `kind` as the frame names it: `marcel.cut_off`, `memory.state`."""
    frames: list[str] = []
    for part in (part for message in messages for part in message.parts):
        pieces = getattr(part, 'content', None)
        if not isinstance(pieces, list) or not pieces:
            continue
        text = ''.join(str(getattr(piece, 'content', piece)) for piece in pieces)
        if text.startswith(f'<pyai:data kind="{kind}"'):
            frames.append(text)
    return frames


def told_of(messages: Sequence[ModelMessage], kind: str) -> list[str]:
    """The sentences that go before the frames of this kind, in their order."""
    said = [getattr(part, 'content', None) for message in messages for part in message.parts]
    return [
        text
        for text in said
        if isinstance(text, str) and text.startswith('<system>') and f'<pyai:data kind="{kind}"' in text
    ]
