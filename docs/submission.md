Approach: The reviewer feedback shows quality depends on how a class is run, not the chess, so I built a 7-part rubric: rapport, inclusion, delivery, closing/homework, warmth, on-screen presentation and AV quality. The app reads the Zoom transcript (or uses Groq Whisper if none), voice prosody and local OpenCV checks on video frames. Code computes hard facts: closing and homework, personal questions in the first 10 minutes, "can you hear me" cues, camera/lighting and student talk rate. An open model (gpt-oss-120b, Groq free tier) scores the softer parts and writes timestamped observations. Code derives the label, applies caps and drops any quote not found in the evidence.

What worked: Closing/homework separated Poor classes, early personal rapport marked Excellent, and AV cues flagged quality-issue classes. Fresh leave-one-out runs: 13/20 exact, 17/20 within one level. Every observation cites a timestamp or metric; no fabricated quotes.

What failed: Counting named questions or praise words misled. Letting the model pick the label was unstable, so code now computes it. The final rule replays at 19/20 within one level, but was tuned on the same 10 recordings. Testing exposed a gap that sent one child's first name to Groq; an audit caught it and it was fixed.

Limitations: Only 10 labelled examples, so generalisation is unproven; Good is rarely predicted; visual checks miss logo tiles and backgrounds; free-tier limits can switch to a weaker fallback model; the no-transcript path is untested on real audio.

Data handling: Video never leaves the server, audio goes to Groq only without a transcript, and the LLM sees only pseudonymised text and metrics.
