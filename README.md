# DroidDeck AltStore / SideStore source

An unofficial source for [DroidDeck for iOS](https://github.com/Droid-Deck/DroidDeck-iOS), so that new releases show up as updates in AltStore or SideStore.

Add this URL (Sources → +):

```
https://raw.githubusercontent.com/shotnine/droiddeck-altstore/main/source.json
```

**Before you install,** read DroidDeck's own [instructions](https://github.com/Droid-Deck/DroidDeck-iOS#installing). It needs iOS 26 or later and an A15 chip or newer, and it has to be unlocked at every start. Keep the app's extension if you are asked about it. Games need the "Increased Memory Limit" right; the developers recommend [iloader](https://github.com/nab138/iloader), which gives it.

## How it works

`update.py` builds `source.json` from DroidDeck's GitHub releases. A GitHub Action runs it every 30 minutes. This repo holds no copy of the app: downloads come straight from the developers' releases, and each version is listed with its SHA-256.

DroidDeck is by [xXJSONDeruloXx](https://github.com/xXJSONDeruloXx) and contributors, under GPL-3.0. Report problems with the app [there](https://github.com/Droid-Deck/DroidDeck-iOS/issues), and problems with this source here.
