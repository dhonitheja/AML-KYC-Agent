# Signed-in local training

Use fictional records only. Run `Start-Pilot.cmd` in a Windows terminal from this
repository after installing `requirements-pilot.txt` with Python 3.12.
First launch prompts privately for three distinct passwords, each 14 to 128
characters. Create them for analyst1, analyst2 and supervisor. Keep them out of
chat and source control. A single operator can set up all three accounts, so this
exercise cannot demonstrate real organizational separation of duties.

Open http://127.0.0.1:8765/ and sign in as analyst1. Choose a working record,
check its bank statement and history, draft a report and open the record.
Submit a recommendation manually. Sign out and sign in as supervisor to review
the evidence and return or approve the recommendation. Sessions last 30 minutes.
The pilot throttles login failures across the local instance.

The account hashes and signed-in data are under the ignored state directory
in training-accounts.json and signed-pilot.sqlite3. Keep local filesystem access
private. This is loopback HTTP with a local account directory, without bank SSO
or production-grade storage. For the original role simulation, explicitly run
`Start-Pilot.cmd --simulate`. It uses a separate pilot.sqlite3 database.

## Offline semantic questions

Run `Start-Pilot.cmd --semantic` to use the CPU with an existing local MiniLM
snapshot. This mode uses the additional packages in `requirements-semantic.txt`
and expects the Hugging Face cache for `sentence-transformers/all-MiniLM-L6-v2`
at revision `c9745ed1d9f207416be6d2e6f8de32d1f16199bf`. The launcher does not
download model weights. Use the plain launcher if this snapshot is unavailable.

Try “Who got paid?”, “Which deposits preceded it?” and “What caused the warning?”
The encoder compares wording against sample questions and displays the selected
source facts. “Tell me more” repeats the previous lookup. Low similarity returns
no evidence. The similarity cutoff is heuristic. Verify the answer against the
record. The history shortcut gives a fuller list than a short answer in chat.

## Optional Ollama evidence selection

With Ollama installed and running locally, download the model once with
`ollama pull qwen2.5:1.5b`. Restart the pilot using `Start-Pilot.cmd --ollama`.
The model download requires internet access. The application uses only the
loopback Ollama endpoint on port 11434. No AWS account is needed.

Ask “Who received the money?” and then “What came in before that?” The model
selects facts from the open alert or screening record. It receives the current
and previous question and selected case evidence, including up to ten prior
transactions. Only valid evidence indexes are rendered. Check relevance against
the source. History, drafts and supervisor reviews use direct record lookup.
Successful model-assisted reads record user, time, item and model in chat_access.
Questions are not persisted there. On model failure, the UI labels the fallback.
The standalone public preview runs record lookup only.
