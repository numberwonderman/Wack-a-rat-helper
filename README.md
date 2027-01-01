# Wak-A-Rat Helper

A small Windows program that plays the Wak-A-Rat minigame in
*Sam & Max Hit the Road*, so that people who can't keep up with it can still
see the rest of the story.

It watches the screen, spots each rat, and presses the matching number key.

**This is meant for accessibility in single-player games. It is not meant for
cheating, and please don't use it or adapt it for online or multiplayer games.**

## The story

Wak-A-Rat shows you 40 rats, and you need to hit 20. Each rat is up for only
about a second and a quarter, and you hit it with the number keys 1 to 5.

My body just couldn't keep up with it. I lost over and over, and the rest of
the game was stuck behind a prize I couldn't win. So on New Year's Eve 2026 I
set out to build a helper, working with Claude, Anthropic's AI. It took four
versions.

**Version 1** refused to start. It decided the game window had changed size.

**Version 2** played, but kept falling just short: 16, 18, 19. It reported
seeing 58 rats in a round that only has 40. Making it faster didn't fix it.
Making it slower didn't fix it either.

**Version 3** scored 19 again, but it also recorded the round, and the
recording explained everything:

- **It was too quick.** A whack doesn't count in the first moment a rat pops
  up. The helper was wasting its first swing on most rats.
- **It was whacking empty holes.** The rats are tall, so a rat in a front hole
  covers the hole behind it. The helper thought both holes had rats.

**Version 4** waits about a quarter of a second, and looks only at the spot
where a rat's neck comes out of the hole. It won the first round it played. I
got the flashlight, and the story carried on.

I felt a little bad about cheating at first. Now I think of it as an
accessibility tool: an assist mode for a game that never had one.

## How to use it

You need Windows, [Python](https://www.python.org/downloads/), and the game
running in [ScummVM](https://www.scummvm.org/).

1. Download this project: click the green **Code** button, then
   **Download ZIP**. Unzip it.
2. Double-click **START_WAK_A_RAT.bat**. The first time, it installs what it
   needs.
3. Minimize the black window.
4. Click on the game and play Wak-A-Rat. Hands off: it starts by itself.

There is no setup. It already knows where the holes are.

| Key | What it does |
| --- | --- |
| F8 | Off or on |
| F6 | Slower, if the machine tilts |
| F7 | Faster |
| F9 | Quit |

Some laptops need **Fn** held down with these keys.

## How it works

- **Seeing:** it captures the game window with `mss`, shrinks it to 320 x 240,
  and checks a small patch at the bottom left of each hole for the brown of a
  rat's neck. No machine learning.
- **Timing:** it whacks a rat between 0.28 and 1.10 seconds after it appears.
  Earlier doesn't count, and later the rat is already leaving.
- **Not tilting the machine:** it always waits at least 0.55 seconds between
  whacks. F6 and F7 change that.
- **Being careful:** it only presses a key when it sees a rat in that hole, and
  only while the game is the front window.
- **Recording:** it saves the last few rounds to `wak_a_rat_recording.zip` in
  its own folder, so problems can be worked out from real data. Nothing is sent
  anywhere.

## Good to know

- It doesn't win every time. If you lose a round, play another.
- It has only been tried on one laptop, with the ScummVM version of the game.

This is a fan project. It isn't connected to the makers of Sam & Max, and it
contains no game files.

## License

[MIT](LICENSE). You can use, change and share this, as long as you keep the
copyright notice. It comes as is, with no warranty.
