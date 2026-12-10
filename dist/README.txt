====================================================
 File Control - User guide
====================================================

WHAT TO COPY
------------
Copy this entire folder to the user's machine:
  - FileControl.exe   (the program)
  - config.json       (the settings, editable)

Keep both files in the same folder.


STARTING THE PROGRAM
--------------------
Simply double-click "FileControl.exe".
No Python or Visual Studio Code installation is required.

Note: on the first launch, Windows may show a SmartScreen warning
("Windows protected your PC"). Click "More info" then "Run anyway".


HOW TO USE
----------
1. Choose a folder or a .zip file to check.
2. Click "Start check".
3. The program lists the rejected files (unsupported format
   or file too large).
4. A question appears: create the .zip archives? Answer Yes or No.
5. If Yes, the archives are created in a new "<name>_NEW" folder
   located next to the original folder/zip.


SETTINGS (config.json)
----------------------
You can open config.json with Notepad to adjust:
  - max_file_size_mb   : maximum size of a file (MB)
  - max_zip_size_mb    : maximum size of a produced archive (MB)
  - allowed_extensions : accepted formats
  - convert_unsupported: convert unsupported formats


FORMAT CONVERSION (optional)
----------------------------
The following formats are converted automatically (no other
software needed), if the target format is allowed:
  - .tar, .tar.gz, .tgz, .gz, .bz2, .xz      -> .zip
  - .docm, .dotx, .dotm                       -> .docx (macros removed)
  - .xlsm, .xltx, .xltm                       -> .xlsx (macros removed)
  - .pptm, .potx, .potm, .ppsx, .ppsm         -> .pptx (macros removed)
  - .tsv                                      -> .csv
  - .msg, .eml, .mhtml, .mht, .html, .htm     -> .pdf (text only)
  - .7z, .rar                                 -> .zip (full 7-Zip extractor bundled)
Other unsupported formats (.odt, .ods, .odp, .rtf, .doc, .xls,
.ppt...) are not converted and are rejected.
