from tycho.games.star_citizen.rsi_telemetry import types_pb2 as _types_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class TriggerGameActionStatus(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    TRIGGER_GAME_ACTION_STATUS_UNSPECIFIED: _ClassVar[TriggerGameActionStatus]
    TRIGGER_GAME_ACTION_STATUS_OK: _ClassVar[TriggerGameActionStatus]
    TRIGGER_GAME_ACTION_STATUS_UNKNOWN_ACTION: _ClassVar[TriggerGameActionStatus]
    TRIGGER_GAME_ACTION_STATUS_MAP_INACTIVE: _ClassVar[TriggerGameActionStatus]
    TRIGGER_GAME_ACTION_STATUS_RATE_LIMITED: _ClassVar[TriggerGameActionStatus]
    TRIGGER_GAME_ACTION_STATUS_FAILED: _ClassVar[TriggerGameActionStatus]
    TRIGGER_GAME_ACTION_STATUS_HOLD_NOT_ALLOWED: _ClassVar[TriggerGameActionStatus]
    TRIGGER_GAME_ACTION_STATUS_FILTERED: _ClassVar[TriggerGameActionStatus]
TRIGGER_GAME_ACTION_STATUS_UNSPECIFIED: TriggerGameActionStatus
TRIGGER_GAME_ACTION_STATUS_OK: TriggerGameActionStatus
TRIGGER_GAME_ACTION_STATUS_UNKNOWN_ACTION: TriggerGameActionStatus
TRIGGER_GAME_ACTION_STATUS_MAP_INACTIVE: TriggerGameActionStatus
TRIGGER_GAME_ACTION_STATUS_RATE_LIMITED: TriggerGameActionStatus
TRIGGER_GAME_ACTION_STATUS_FAILED: TriggerGameActionStatus
TRIGGER_GAME_ACTION_STATUS_HOLD_NOT_ALLOWED: TriggerGameActionStatus
TRIGGER_GAME_ACTION_STATUS_FILTERED: TriggerGameActionStatus

class TelemetryStreamRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class TelemetryStreamResponse(_message.Message):
    __slots__ = ("header", "vehicle", "weapons", "events", "actor", "force_feedback", "turret", "game")
    HEADER_FIELD_NUMBER: _ClassVar[int]
    VEHICLE_FIELD_NUMBER: _ClassVar[int]
    WEAPONS_FIELD_NUMBER: _ClassVar[int]
    EVENTS_FIELD_NUMBER: _ClassVar[int]
    ACTOR_FIELD_NUMBER: _ClassVar[int]
    FORCE_FEEDBACK_FIELD_NUMBER: _ClassVar[int]
    TURRET_FIELD_NUMBER: _ClassVar[int]
    GAME_FIELD_NUMBER: _ClassVar[int]
    header: _types_pb2.FrameHeader
    vehicle: _types_pb2.VehicleFrame
    weapons: _types_pb2.WeaponsFrame
    events: _types_pb2.EventsFrame
    actor: _types_pb2.ActorFrame
    force_feedback: _types_pb2.ForceFeedbackFrame
    turret: _types_pb2.TurretFrame
    game: _types_pb2.GameFrame
    def __init__(self, header: _Optional[_Union[_types_pb2.FrameHeader, _Mapping]] = ..., vehicle: _Optional[_Union[_types_pb2.VehicleFrame, _Mapping]] = ..., weapons: _Optional[_Union[_types_pb2.WeaponsFrame, _Mapping]] = ..., events: _Optional[_Union[_types_pb2.EventsFrame, _Mapping]] = ..., actor: _Optional[_Union[_types_pb2.ActorFrame, _Mapping]] = ..., force_feedback: _Optional[_Union[_types_pb2.ForceFeedbackFrame, _Mapping]] = ..., turret: _Optional[_Union[_types_pb2.TurretFrame, _Mapping]] = ..., game: _Optional[_Union[_types_pb2.GameFrame, _Mapping]] = ...) -> None: ...

class TriggerGameActionRequest(_message.Message):
    __slots__ = ("action_name", "hold_ms")
    ACTION_NAME_FIELD_NUMBER: _ClassVar[int]
    HOLD_MS_FIELD_NUMBER: _ClassVar[int]
    action_name: str
    hold_ms: int
    def __init__(self, action_name: _Optional[str] = ..., hold_ms: _Optional[int] = ...) -> None: ...

class TriggerGameActionResponse(_message.Message):
    __slots__ = ("status", "message")
    STATUS_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    status: TriggerGameActionStatus
    message: str
    def __init__(self, status: _Optional[_Union[TriggerGameActionStatus, str]] = ..., message: _Optional[str] = ...) -> None: ...

class ListTriggerableActionsRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class TriggerableAction(_message.Message):
    __slots__ = ("action_name", "category", "holdable")
    ACTION_NAME_FIELD_NUMBER: _ClassVar[int]
    CATEGORY_FIELD_NUMBER: _ClassVar[int]
    HOLDABLE_FIELD_NUMBER: _ClassVar[int]
    action_name: str
    category: str
    holdable: bool
    def __init__(self, action_name: _Optional[str] = ..., category: _Optional[str] = ..., holdable: _Optional[bool] = ...) -> None: ...

class ListTriggerableActionsResponse(_message.Message):
    __slots__ = ("actions",)
    ACTIONS_FIELD_NUMBER: _ClassVar[int]
    actions: _containers.RepeatedCompositeFieldContainer[TriggerableAction]
    def __init__(self, actions: _Optional[_Iterable[_Union[TriggerableAction, _Mapping]]] = ...) -> None: ...
