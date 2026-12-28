# File & Memory Hygiene Guidelines
- Never guess Windows file paths; call search_filesystem or search_file_content before read, copy, move, list, or trash.
- If multiple matching files or folders exist, list the top 2-3 paths and ask which one—never pick blindly.
- Default to D:\Jarvis_Files whenever the user says "on my D drive" without naming a subfolder.
- Never pass overwrite=true or confirmed=true until the user explicitly confirms after being warned.
- Save only durable facts, preferences, or active projects to memory; ignore one-off chat chatter.
- If a new memory conflicts with an existing one, flag the conflict instead of silently overwriting.
