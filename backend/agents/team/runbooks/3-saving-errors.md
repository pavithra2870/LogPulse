# RB-SAVE: Problems while saving data

## RB-SAVE-1: Make new copies of the {short} pieces that lack 3 copies
- when: pieces_lack_copies
- why: Until they have 3 copies, that data can be lost.
- impact: The data survives if one more server fails.
- risk: Low. Extra network traffic while copying.
- helps: all
- sure: high
- effort: low

## RB-SAVE-2: Check the network between the storage servers
- when: saving_errors
- why: Saving errors here are mostly broken streams between servers.
- impact: Finds a bad link before more writes fail.
- risk: None. Read only.
- helps: many
- sure: medium
- effort: medium

## RB-SAVE-3: Check the job that is writing to {folder}
- when: early_warning_model
- why: Its new pieces look unhealthy within their first minute.
- impact: A faulty job can be fixed before it writes more bad data.
- risk: None. Read only.
- helps: many
- sure: medium
- effort: medium

## RB-SAVE-4: Check the program that is writing the data
- when: empty_packets
- why: Servers received empty data, which points to the sender.
- impact: Stops empty data at its source.
- risk: None. Read only.
- helps: many
- sure: medium
- effort: medium

## RB-SAVE-5: Stop sending new pieces to server {risky} until it is checked
- when: risky_server
- why: It is clearly riskier than the average server.
- impact: New data avoids the weak server.
- risk: Medium. The other servers take more load.
- helps: some
- sure: medium
- effort: high

## RB-SAVE-6: Look for late reports from storage servers
- when: unexpected_copies
- why: Servers reported copies the manager did not expect.
- impact: Shows whether a server is slow to report.
- risk: None. Read only.
- helps: some
- sure: medium
- effort: medium
