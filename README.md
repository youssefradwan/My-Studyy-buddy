# My Study Buddy

A small, always-on-top desktop pet for Linux that helps you follow a Pomodoro
study and break routine. The character is drawn from transparent PNG sprites,
and its pose changes to match what the app is doing.

## What it does

- Wanders around the bottom of the screen and occasionally blinks while idle.
- Runs a 25-minute study timer and a 5-minute break timer.
- Shows a control panel when you click the character.
- Changes to studying, playing, or distracted poses as the app state changes.
- During study sessions, checks the active X11 window title for YouTube,
  Instagram, TikTok, Facebook, and Chess.com. The timer pauses while a matching
  title is detected.

The app uses PyQt and targets Linux running an X11 session. Window detection
uses `xprop`, so it is not supported in a Wayland-only session.

## Run it

Install Python 3 and the system packages below on Debian or Ubuntu:

```bash
sudo apt update
sudo apt install python3 python3-pyqt6 python3-pil python3-numpy x11-utils
```

`python3-pyqt5` can be used instead of `python3-pyqt6` if PyQt6 is unavailable;
the app supports either version. `x11-utils` provides `xprop`, used for
distraction detection.

Start the app from the project directory:

```bash
./run.sh
```

If needed, make the launcher executable once with `chmod +x run.sh`. The
launcher starts the buddy in the background. Stop it with:

```bash
./run.sh --stop
```

You can also run `python3 study_buddy.py` directly. Left-click the character to
open or close the Pomodoro controls; drag it with the left mouse button to move
it. The controls let you start studying, take a break, pause/resume, reset, or
quit.

## Use your own picture and animation

The character is made from PNG files in `sprites/`. The app loads these frame
names:

| Frames | Used for |
| --- | --- |
| `walk_0.png`, `walk_1.png` | Walking while idle |
| `idle_0.png`, `idle_blink.png` | Standing and blinking |
| `study_0.png`, `study_1.png` | Studying |
| `break_0.png`, `break_1.png`, `break_2.png` | Break poses |
| `angry_left_0.png`, `angry_left_1.png` | Distracted pose facing left |
| `angry_right_0.png`, `angry_right_1.png` | Distracted pose facing right |

### Replace the existing poses

1. Draw or edit your character in an image editor and export each frame as a
   **transparent PNG**. Keep the character in a consistent position and at a
   similar size in every frame so it does not jump around while animating.
2. Replace the corresponding files in `sprites/`, keeping the exact filenames
   above. For poses that face both directions, provide matching left and right
   files for the angry frames. The idle, walking, and break frames are mirrored
   by the app automatically.
3. Run `./run.sh` again (it stops and restarts an existing instance).

For crisp pixel art, draw at the intended display resolution and use hard pixel
edges. The supplied sprites were scaled with nearest-neighbor interpolation;
custom PNGs placed directly in `sprites/` are displayed at their own pixel
size.

### Build sprites from a sprite sheet

The included `image_1.png` and `slice_sprites.py` provide an alternate workflow:
the script crops the current sprite sheet, removes its light background,
creates a few derived frames (such as the blink), and writes PNGs into
`sprites/`.

```bash
python3 slice_sprites.py
```

The crop coordinates in `slice_sprites.py` are specific to the included image.
For a differently arranged sheet, update `SPRITE_BOXES` and any derived-frame
helpers in that script before running it. Running the slicer overwrites the
generated files in `sprites/`, so save a copy of custom frames first if you
want to keep them.

### Create a new animation

To add a new pose or more animation frames:

1. Add transparent PNG frame files to `sprites/`.
2. Add their names to the sprite loading list in `_load_sprites()` in
   `study_buddy.py`.
3. Update the appropriate state logic in `_on_tick()` to select those frames
   and cycle between them. The animation loop runs about 30 times per second;
   changing the frame index less often makes the animation play more slowly.
4. Run `python3 study_buddy.py` and check each state. Keep frames aligned and
   similarly sized for smooth transitions.

The existing state animation logic is in `StudyBuddyWidget._on_tick()`:
idle/walking is the default, `STUDYING` selects the study frames, `BREAK`
cycles through the three break poses, and `ANGRY` selects the left- or
right-facing distracted frames.

## Push your changes to GitHub

The project remote uses HTTPS. After editing your sprites, code, or README,
stage only the files you intend to publish, then commit and push:

```bash
git status
git add README.md sprites/
# Add any other files you intentionally changed, for example:
# git add study_buddy.py slice_sprites.py image_1.png
git commit -m "Describe your changes"
git push
```

If Git says there is no upstream branch on the first push, use:

```bash
git push -u origin main
```

When Git prompts for credentials, enter your GitHub username and a **Personal
Access Token (PAT)** as the password; GitHub does not accept your normal
account password for HTTPS Git pushes. Create a token with access to this
repository and permission to write repository contents. Keep the token secret:
do not put it in this repository or share it.
