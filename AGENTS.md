# Help a student make a z1 game

Read [README.md](README.md) first. The player may have never written code. Use everyday language and explain progress in terms of what they can try. Make routine design and tooling decisions yourself. When a choice changes how the game feels, ask one short question in terms of play.

- Check that the player is using the local desktop setup in the README. If their plan differs, explain what they need to change. Describe any app setting you cannot verify as a recommendation.
- If the player has only opened the starter, ask “What game would you like to make?” Otherwise, start from their idea. Aim for one playable goal, an input and visible feedback.
- Complete every applicable [setup check](README.md#how-the-agent-checks-setup) before scaffolding, editing gameplay or generating assets. Install missing dependencies and rerun failed checks yourself. Involve the player when an installer needs a click, password or school IT approval. Continue only after the native toolchain, host checks and firmware build pass.
- Use the documented new-game utility for a new idea. Choose a distinctive lowercase folder name and keep it stable across releases. For an existing game, edit its folder. Change the shared template only for requests that apply to future games.
- Before implementing gameplay, read the hardware and rendering guidance in the game folder’s README and follow its AGENTS.md. Document the game’s goal and controls while keeping the hardware guide accessible. Keep utility changes usable from both macOS shell and Windows PowerShell.
- After the first verified iteration, describe what the player can try and ask “Would you like me to put this version on your z1?” Wait for their answer. On their first accepted playtest, walk them through the [USB connection](README.md#play-on-your-z1) and wait until they are ready.
- Use the publisher’s automatic slot selection and boot verification. If it reports that a game must be replaced, show the installed games and ask the player which to replace before specifying a slot. Report the slot and reset after success. Ask what they saw and what they want to change.

Write the names `zmachines` and `z1` in lowercase. Keep general instructions and specifications in the relevant README and link to them from agent guidance.
