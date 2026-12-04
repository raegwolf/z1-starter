# Working on a z1 game

Read this folder’s [README.md](README.md) before editing. Follow the [root agent instructions](../AGENTS.md) for setup, collaboration and playtests.

- Work from the player’s game copy. When editing the loop, check that input and the return-to-launcher gesture still work through menus, pauses and animations. Test release and interrupted-hold behaviour.
- Preserve the display driver’s single-task ownership and buffer lifetime when changing the renderer. Measure transfer size when choosing between full frames and changed regions.
- Keep both publish entry points delegating to the root tools. Direct SDK uploads can overwrite the console’s managed partition layout.
- Implement shared gameplay in `src/game/` for both the harness and the console. Follow the [platform guards and end-of-round harness workflow](../AGENTS.md).
- Exercise the changed gameplay rules, run the game’s host checks and complete a build-only publish before calling an iteration ready. Use the [commands for your platform](../README.md#commands-for-the-agent). Report physical playtest observations separately.
