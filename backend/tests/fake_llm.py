"""Scripted stand-in for OpenAIRealtimeLLMService (test-only)."""
import asyncio
from types import SimpleNamespace

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    InputAudioRawFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMMessagesAppendFrame,
    LLMServiceMetadataFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    StartFrame,
    TranscriptionFrame,
    TTSTextFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.openai.realtime import events
from pipecat.turns.user_turn_strategies import ExternalUserTurnStrategies
from pipecat.utils.time import time_now_iso8601

UP = FrameDirection.UPSTREAM


class FakeRealtimeLLM(FrameProcessor):
    """Stands in for OpenAIRealtimeLLMService: same frames and events, scripted content."""

    def __init__(self, script=None):
        super().__init__()
        self._register_event_handler("on_conversation_item_created")
        self.functions = {}
        self.results = []
        self._script = script
        self._started = False
        self._stops = 0
        self.audio_frames = 0
        self.bot_started = 0
        self.appended = []  # LLMMessagesAppendFrame messages that reached the LLM
        self._tick = asyncio.Event()

    def register_function(self, name, handler):
        self.functions[name] = handler

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame):
            # What a realtime service with its own turn detection announces at start.
            await self.broadcast_frame(LLMServiceMetadataFrame, service_name="fake",
                                       is_realtime_service=True,
                                       user_turn_strategies=ExternalUserTurnStrategies())
        elif isinstance(frame, LLMContextFrame) and not self._started:
            self._started = True
            if self._script:
                self.create_task(self._script(self))
        elif isinstance(frame, UserStoppedSpeakingFrame):
            self._stops += 1
        elif isinstance(frame, InputAudioRawFrame):
            self.audio_frames += 1
        elif isinstance(frame, LLMMessagesAppendFrame):
            self.appended += frame.messages
        elif isinstance(frame, BotStartedSpeakingFrame) and direction == UP:
            self.bot_started += 1
        self._tick.set()

    async def _until(self, pred):
        async with asyncio.timeout(5):
            while not pred():
                self._tick.clear()
                await self._tick.wait()

    async def user_turn(self):
        """Speech start + stop; returns once the aggregator has opened and closed the turn."""
        n = self._stops
        await self.push_frame(ProposedUserStartedSpeakingFrame(), UP)
        await self.push_frame(ProposedUserStoppedSpeakingFrame(), UP)
        # The turn-started handler task is created before the stop is even processed,
        # and tasks run FIFO, so it has run by the time the stop frame gets here.
        await self._until(lambda: self._stops > n)

    async def audio_item(self, item_id):
        item = events.ConversationItem(id=item_id, type="message", role="user",
                                       content=[events.ItemContent(type="input_audio")])
        await self._call_event_handler("on_conversation_item_created", item_id, item)

    async def transcript(self, item_id, text):
        evt = events.ConversationItemInputAudioTranscriptionCompleted(
            type="conversation.item.input_audio_transcription.completed",
            event_id="e", item_id=item_id, content_index=0, transcript=text)
        await self.push_frame(TranscriptionFrame(text, "", time_now_iso8601(), result=evt), UP)

    async def call(self, name, **args):
        out = []

        async def cb(result, properties=None):
            out.append(result)

        await self.functions[name](SimpleNamespace(arguments=args, result_callback=cb))
        self.results.append(out[0])
        return out[0]

    async def say(self, text):
        await self.push_frame(LLMFullResponseStartFrame())
        await self.push_frame(TTSTextFrame(text, text_type="sentence"))
        await self.push_frame(LLMFullResponseEndFrame())
