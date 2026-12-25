# ISSUE-326: Three file messages don't say what to do next
Status: VERIFIED
Severity: S3
Owner: fixer-imports
Area: Import, bad files
Tester: 3, cycle 1
Rubric: 3, 7

## Persona and goal
The owner picks the wrong thing from their phone.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light. On /imports/new/ choose t3/bad/: an empty CSV, a photo, a note.txt.

## Expected, and what happened
Expected: what it is, and what to do.
Happened: the empty file says "The submitted file is empty." and stops. The photo gets a long list of file formats, not "This is a photo; download the statement from your bank instead". The note says "no transactions we can find to map". The messages for locked PDFs, scanned PDFs, files over 4 MB, CSVs with only a header and unknown layouts are all good.

## Suspected files and cause
The empty message is Django's `FileField` default. The photo falls to the general unsupported message in `apps/imports/`.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: 00bbe0b. Empty: 'This file is empty. Download it from your bank again.' PNG, JPEG, HEIC, GIF and WebP: 'This is a picture, and pictures can't be read. Download the statement itself...' A note: each transaction needs a date with its year, a description and an amount, and what to download.

## Retest notes
- tester 3, retest on 09f0f74: 390 px: empty file, PNG, HEIC and a note each say what it is and what to download, right under the file's name, in view. Review with only a refused file says 'None of these can be read.' t3/shots/rim.png, rjm.png.
