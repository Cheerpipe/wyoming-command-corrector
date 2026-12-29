"""The proxy, between a real Wyoming client and a simulated speech-to-text."""

import asyncio
import json
import os
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

import pytest
from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.client import AsyncTcpClient
from wyoming.error import Error
from wyoming.event import Event
from wyoming.info import Describe, Info

from command_corrector.wyoming.framing import RawEvent, make_event, read_event, write_event
from command_corrector.wyoming.server import ProxyServer
from command_corrector.wyoming.session import SUFFIX, Vocabulary
from fakes.stt import INFO, FakeStt


async def shout(text: str, language: str | None, _: float | None = None) -> str:
    """A corrector that is easy to recognize."""
    return f"{text.upper()} [{language}]"


@asynccontextmanager
async def proxy(
    stt: FakeStt, *, vocabulary: Vocabulary | None = None, correct: object = shout
) -> AsyncIterator[tuple[ProxyServer, AsyncTcpClient]]:
    await stt.start()
    server = ProxyServer("tcp://127.0.0.1:0", stt.uri, correct, vocabulary)  # type: ignore[arg-type]
    async with server, AsyncTcpClient("127.0.0.1", server.port) as client:
        yield server, client
    await stt.stop()


async def answer(client: AsyncTcpClient) -> Event | None:
    async with asyncio.timeout(5):
        return await client.read_event()


async def speak(client: AsyncTcpClient, chunks: Sequence[bytes], language: str = "es") -> None:
    await client.write_event(Transcribe(language=language).event())
    await client.write_event(AudioStart(rate=16000, width=2, channels=1).event())
    for audio in chunks:
        await client.write_event(AudioChunk(rate=16000, width=2, channels=1, audio=audio).event())
    await client.write_event(AudioStop().event())


async def test_only_the_transcript_changes_and_the_audio_is_intact() -> None:
    stt = FakeStt("hola")
    chunks = [os.urandom(size) for size in (2, 1024, 200_000)]
    async with proxy(stt) as (_, client):
        await speak(client, chunks, "es-CL")
        event = await answer(client)
        assert event is not None
        assert Transcript.from_event(event).text == "HOLA [es-CL]"
        assert [e.payload for e in stt.received if e.type == "audio-chunk"] == chunks
        assert [e.type for e in stt.received if e.type != "audio-chunk"] == [
            "transcribe",
            "audio-start",
            "audio-stop",
        ]


async def test_unknown_events_and_fields_pass_byte_by_byte() -> None:
    received: list[bytes] = []

    async def echo(_: FakeStt, event: RawEvent, writer: asyncio.StreamWriter) -> bool:
        received.append(event.raw)
        await write_event(writer, event)
        return True

    stt = FakeStt(script=echo)
    await stt.start()
    async with ProxyServer("tcp://127.0.0.1:0", stt.uri, shout) as server:
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        # Written by hand: an odd header, data in two places and binary content.
        extra = b'{"b": 2}'
        header: dict[str, object] = {
            "type": "new-thing",
            "data": {"a": "\u00f1"},
            "odd": [1],
            "version": "9.9.9",
        }
        header |= {"data_length": len(extra), "payload_length": 3}
        raw = json.dumps(header).encode() + b"\n" + extra + b"\x00\n\xff"
        writer.write(raw)
        assert await reader.readexactly(len(raw)) == raw
        assert received == [raw]
        writer.close()
    await stt.stop()


async def test_a_header_longer_than_the_buffer() -> None:
    async def models(_: FakeStt, event: RawEvent, writer: asyncio.StreamWriter) -> bool:
        line = json.dumps({"type": "info", "data": {"asr": [], "x": "y" * 300_000}})
        writer.write(line.encode() + b"\n")
        return True

    async with proxy(FakeStt(script=models)) as (_, client):
        await client.write_event(Describe().event())
        reader = client._reader
        assert reader is not None
        reader._limit = 1_000_000  # type: ignore[attr-defined]
        event = await answer(client)
        assert event is not None
        assert len(event.data["x"]) == 300_000


async def test_an_answer_before_the_audio_ends() -> None:
    async def early(_: FakeStt, event: RawEvent, writer: asyncio.StreamWriter) -> bool:
        if event.type == "audio-chunk":
            await write_event(writer, make_event("transcript", {"text": "ya"}))
        return True

    async def correct(text: str, language: str | None, took: float | None) -> str:
        assert took is None, "there is no time to measure"
        return f"{text.upper()} [{language}]"

    async with proxy(FakeStt(script=early), correct=correct) as (_, client):
        await client.write_event(Transcribe(language="es").event())
        await client.write_event(AudioChunk(16000, 2, 1, b"12").event())
        event = await answer(client)
        assert event is not None
        assert event.data["text"] == "YA [es]"


async def test_partial_texts_pass_untouched_and_the_order_is_kept() -> None:
    async def streaming(_: FakeStt, event: RawEvent, writer: asyncio.StreamWriter) -> bool:
        if event.type == "audio-stop":
            for kind, data in (
                ("transcript-start", {"language": "es"}),
                ("transcript-chunk", {"text": "ho"}),
                ("transcript-chunk", {"text": "hola"}),
                ("transcript", {"text": "hola", "context": {"id": 1}, "future": True}),
                ("transcript-stop", {}),
            ):
                await write_event(writer, make_event(kind, data))
        return True

    async def slow(text: str, language: str | None, took: float | None) -> str:
        assert took is not None
        assert took >= 0
        await asyncio.sleep(0.05)
        return text.upper()

    async with proxy(FakeStt(script=streaming), correct=slow) as (_, client):
        await speak(client, [])
        events = [await answer(client) for _ in range(5)]
        assert [(e.type, e.data.get("text")) for e in events if e] == [
            ("transcript-start", None),
            ("transcript-chunk", "ho"),
            ("transcript-chunk", "hola"),
            ("transcript", "HOLA"),
            ("transcript-stop", None),
        ]
        assert events[3] is not None
        assert events[3].data["context"] == {"id": 1}
        assert events[3].data["future"] is True


async def test_info_is_the_real_one_with_another_name() -> None:
    async with proxy(FakeStt()) as (_, client):
        await client.write_event(Describe().event())
        event = await answer(client)
        assert event is not None
        program = event.data["asr"][0]
        assert program["name"] == f"Fake STT {SUFFIX}"
        assert {**program, "name": "Fake STT"} == INFO["asr"][0]
        assert event.data["from_the_future"] == 1
        info = Info.from_event(event)
        assert not info.asr[0].supports_transcript_streaming
        assert info.asr[0].requires_external_vad


async def test_errors_pass_and_nobody_is_left_waiting() -> None:
    async def failing(_: FakeStt, event: RawEvent, writer: asyncio.StreamWriter) -> bool:
        if event.type == "audio-stop":
            await write_event(writer, make_event("error", {"text": "no", "code": "x"}))
            return False
        return True

    async with proxy(FakeStt(script=failing)) as (_, client):
        await speak(client, [])
        event = await answer(client)
        assert event is not None
        assert event.data == {"text": "no", "code": "x"}
        assert await answer(client) is None


async def test_a_speech_to_text_that_hangs_up_gives_an_error() -> None:
    async def hang_up(_: FakeStt, event: RawEvent, __: asyncio.StreamWriter) -> bool:
        return event.type != "audio-stop"

    async with proxy(FakeStt(script=hang_up)) as (_, client):
        await speak(client, [b"12"])
        event = await answer(client)
        assert event is not None
        assert Error.is_type(event.type)
        assert await answer(client) is None


async def test_a_speech_to_text_that_is_off_gives_an_error() -> None:
    stt = FakeStt()
    await stt.start()
    uri = stt.uri
    await stt.stop()
    async with (
        ProxyServer("tcp://127.0.0.1:0", uri, shout) as server,
        AsyncTcpClient("127.0.0.1", server.port) as client,
    ):
        event = await answer(client)
        assert event is not None
        assert Error.is_type(event.type)


async def test_a_client_that_leaves_closes_the_other_side() -> None:
    stt = FakeStt()
    async with proxy(stt) as (_, client):
        await client.write_event(Transcribe(language="es").event())
        await client.disconnect()
        async with asyncio.timeout(5):
            while not stt.closed_connections:
                await asyncio.sleep(0.01)


async def test_several_sessions_do_not_mix() -> None:
    async def repeat_language(_: FakeStt, event: RawEvent, writer: asyncio.StreamWriter) -> bool:
        if event.type == "audio-chunk":
            text = event.payload.decode()
            await asyncio.sleep(0.01)
            await write_event(writer, make_event("transcript", {"text": text}))
        return True

    stt = FakeStt(script=repeat_language)
    async with proxy(stt) as (server, _):

        async def one(number: int) -> None:
            async with AsyncTcpClient("127.0.0.1", server.port) as client:
                await speak(client, [f"t{number}".encode()], f"l{number}")
                event = await answer(client)
                assert event is not None
                assert event.data["text"] == f"T{number} [l{number}]"

        await asyncio.gather(*(one(number) for number in range(30)))


async def test_names_and_phrases_are_sent_only_if_there_are_any() -> None:
    stt = FakeStt("x")
    words = (["Velador", "Cocina"], ["a dormir"])
    async with proxy(stt, vocabulary=lambda: words) as (_, client):
        await speak(client, [])
        await answer(client)
        assert stt.received[0].data == {
            "language": "es",
            "transcript_names": ["Velador", "Cocina"],
            "transcript_terms": ["a dormir"],
        }
        await client.write_event(Transcribe(transcript_names=["Mine"]).event())
        await client.write_event(AudioStop().event())
        await answer(client)
        assert stt.received[-2].data == {
            "transcript_names": ["Mine"],
            "transcript_terms": ["a dormir"],
        }
    stt = FakeStt("x")
    async with proxy(stt, vocabulary=lambda: ([], [])) as (_, client):
        await speak(client, [])
        await answer(client)
        assert stt.received[0].data == {"language": "es"}


async def test_slow_audio_does_not_pile_up() -> None:
    gate = asyncio.Event()

    async def stuck(_: FakeStt, event: RawEvent, __: asyncio.StreamWriter) -> bool:
        await gate.wait()
        return True

    async with proxy(FakeStt(script=stuck)) as (_, client):
        await client.write_event(Transcribe().event())
        chunk = AudioChunk(16000, 2, 1, bytes(100_000)).event()
        sent = 0
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(1):
                while True:
                    await client.write_event(chunk)
                    sent += 1
        assert sent < 200  # the sender was stopped long before filling the memory
        gate.set()


async def test_garbage_closes_the_session_and_not_the_server() -> None:
    stt = FakeStt("hola")
    async with proxy(stt) as (server, client):
        for garbage in (b"GET / HTTP/1.1\r\n\r\n", b"[]\n", b'{"type": "x", "data_length": -4}\n'):
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
            writer.write(garbage)
            async with asyncio.timeout(5):
                assert await reader.read() == b""
            writer.close()
        await speak(client, [])
        assert await answer(client) is not None


async def test_stopping_lets_a_sentence_finish() -> None:
    async def slow(_: FakeStt, event: RawEvent, writer: asyncio.StreamWriter) -> bool:
        if event.type == "audio-stop":
            await asyncio.sleep(0.2)
            await write_event(writer, make_event("transcript", {"text": "fin"}))
            return False
        return True

    async with proxy(FakeStt(script=slow)) as (server, client):
        await speak(client, [])
        await asyncio.sleep(0.05)
        stopping = asyncio.create_task(server.stop())
        event = await answer(client)
        assert event is not None
        assert event.data["text"] == "FIN [es]"
        async with asyncio.timeout(2):
            await stopping


async def test_the_reader_accepts_what_the_library_writes() -> None:
    reader = asyncio.StreamReader()
    reader.feed_data(make_event("x", {"a": 1}, b"zz").raw)
    reader.feed_eof()
    event = await read_event(reader)
    assert event is not None
    assert (event.type, event.data, event.payload) == ("x", {"a": 1}, b"zz")
    assert await read_event(reader) is None
