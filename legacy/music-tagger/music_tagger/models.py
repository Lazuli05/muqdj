from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass
class TrackMetadata:
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    album_artist: Optional[str] = None
    track_number: Optional[int] = None
    total_tracks: Optional[int] = None
    disc_number: Optional[int] = None
    total_discs: Optional[int] = None
    year: Optional[str] = None
    genre: Optional[str] = None
    mb_recording_id: Optional[str] = None
    mb_release_id: Optional[str] = None
    mb_release_group_id: Optional[str] = None
    cover_url: Optional[str] = None


@dataclass
class LocalTrack:
    path: Path
    extension: str
    duration_sec: float = 0.0
    existing: TrackMetadata = field(default_factory=TrackMetadata)
    has_cover_art: bool = False
    lrc_path: Optional[Path] = None
    has_synced_lrc: bool = False
    has_unsynced_lrc: bool = False
    embedded_lyrics: Optional[str] = None


@dataclass
class ProcessingOptions:
    rename_format: str = "## - Song"
    rename_files: bool = True
    rename_folder: bool = True
    folder_format: str = "Artist - Album"
    overwrite_metadata: bool = False  # False = only fill missing metadata
    overwrite_cover_art: bool = False  # False = only embed if not present
    fetch_synced_lyrics: bool = True  # Overwrite unsynced / missing lyrics with synced .lrc
    embed_synced_lyrics: bool = True  # Also store synced lyrics inside audio tag
    dry_run: bool = False
    auto_start_on_drop: bool = True


@dataclass
class TrackPlan:
    local: LocalTrack
    identified: TrackMetadata = field(default_factory=TrackMetadata)
    merged: TrackMetadata = field(default_factory=TrackMetadata)
    updated_fields: list[str] = field(default_factory=list)
    confidence: float = 0.0
    needs_cover: bool = False
    cover_image: Any = None  # CoverImage | None
    cover_status: str = "Unchanged"
    synced_lyrics: Optional[str] = None
    lyrics_status: str = "Unchanged"
    proposed_stem: str = ""
    proposed_filename: str = ""
    metadata_status: str = "Unchanged"
    error: Optional[str] = None


@dataclass
class AlbumPlan:
    folder: Path
    artist: str = ""
    album: str = ""
    year: Optional[str] = None
    is_single_album: bool = True
    distinct_album_count: int = 0
    proposed_folder_name: str = ""
    tracks: list[TrackPlan] = field(default_factory=list)
    status: str = "pending"  # pending | applying | applied | rejected | error
    applied_folder: Optional[Path] = None
    error: Optional[str] = None


@dataclass
class TrackResult:
    original_path: Path
    new_path: Path
    identified_album: str = ""
    identified_title: str = ""
    identified_artist: str = ""
    metadata_status: str = "Unchanged"
    cover_art_status: str = "Unchanged"
    lyrics_status: str = "Unchanged"
    rename_status: str = "Unchanged"
    error: Optional[str] = None
    confidence: float = 0.0
