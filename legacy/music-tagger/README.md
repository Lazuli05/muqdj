# Music Tagger

A standalone Windows desktop app (`.exe`) that automatically organizes MP3 and FLAC music folders:

- **Drag & Drop**: Drag a folder directly onto `MusicTagger.exe` in Windows Explorer, or drag folders/files into the app window.
- **Album & Track Identification**: Uses MusicBrainz (with iTunes Search fallback) plus existing tags, folder names, and track durations to identify the album and tracks.
- **Metadata Tagging**: Fills in missing tags (`title`, `artist`, `album`, `albumartist`, `tracknumber`, `discnumber`, `year`, `genre`) for both MP3 (ID3v2.3) and FLAC (Vorbis comments) without overwriting existing tags unless you enable overwrite.
- **Cover Art Embedding**: Downloads cover art from Cover Art Archive / iTunes (or uses local `cover.jpg`/`folder.jpg`) and embeds it when not already present.
- **Custom File Renaming**: Renames audio files and keeps paired `.lrc` files in sync using customizable templates like `## - Song`, `# - Song`, `## - Artist - Song`, etc.
- **Synced Lyrics Upgrade**: Checks existing `.lrc` files; if missing or unsynced, fetches timestamped synced lyrics from LRCLIB and overwrites the unsynced `.lrc` (and optionally embeds synced lyrics into the audio tags). Already-synced `.lrc` files are preserved.

## Running the Standalone `.exe`

Double-click `dist\MusicTagger.exe`, or drag any music folder directly onto `dist\MusicTagger.exe`.

## Running from Source

```powershell
.\.venv\Scripts\python.exe main.py
```

### Headless CLI Mode

```powershell
.\.venv\Scripts\python.exe main.py --cli --dry-run "C:\Path\To\Album"
```

## Rebuilding the `.exe`

```powershell
.\.venv\Scripts\pyinstaller.exe --noconfirm --onefile --windowed --name MusicTagger main.py
```
