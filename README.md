# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/lucaggett/diytracker/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                     |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|----------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| diytracker/\_\_init\_\_.py               |        0 |        0 |        0 |        0 |    100% |           |
| diytracker/app.py                        |      131 |       15 |       14 |        3 |     82% |59-63, 72-73, 112, 146-147, 156-157, 191-193 |
| diytracker/blueprints/\_\_init\_\_.py    |        0 |        0 |        0 |        0 |    100% |           |
| diytracker/blueprints/admin.py           |      745 |       79 |      158 |       30 |     86% |141, 146-153, 281, 343, 347-348, 385-386, 389, 403-406, 425, 473, 481, 530-\>535, 579-\>595, 581, 639-651, 662-665, 737, 791-\>783, 800-\>804, 834-835, 864-865, 877-879, 880-\>883, 890-901, 908-914, 951-\>949, 975-977, 1008-\>1010, 1020-1021, 1061-1062, 1098-1099, 1103, 1116, 1190, 1230, 1254-1260, 1279, 1366, 1376-\>1378, 1387, 1395-\>1397 |
| diytracker/blueprints/api.py             |       86 |        1 |       18 |        0 |     99% |        41 |
| diytracker/blueprints/auth.py            |       54 |        5 |       18 |        3 |     86% |71, 76-78, 80 |
| diytracker/blueprints/band.py            |       80 |        5 |       24 |        5 |     90% |38, 50, 69, 162, 166 |
| diytracker/blueprints/promoter.py        |      166 |        5 |       34 |        4 |     96% |83, 181, 262-263, 297 |
| diytracker/blueprints/public.py          |      432 |        5 |      114 |        2 |     99% |344, 829-831, 1110 |
| diytracker/blueprints/submissions.py     |      296 |       18 |       74 |        7 |     93% |119-\>121, 205-206, 249-250, 300, 318, 374, 382-384, 462, 502, 506-508, 525-\>535, 531-533 |
| diytracker/cli.py                        |      279 |      141 |       72 |        4 |     50% |63, 74-87, 106, 122-129, 151, 184-205, 286-294, 301-363, 391-524, 547, 554-556 |
| diytracker/config.py                     |       60 |       16 |        4 |        0 |     72% |23, 83-107 |
| diytracker/forms.py                      |      191 |        0 |        2 |        0 |    100% |           |
| diytracker/models.py                     |      362 |       15 |        4 |        1 |     96% |50-\>exit, 131, 239, 349, 377, 398, 432, 465, 497, 607, 706, 722, 741, 758, 780, 801 |
| diytracker/paths.py                      |       13 |        0 |        2 |        0 |    100% |           |
| diytracker/services/\_\_init\_\_.py      |        0 |        0 |        0 |        0 |    100% |           |
| diytracker/services/abuse.py             |       23 |        3 |        8 |        2 |     84% | 54, 65-66 |
| diytracker/services/accounts.py          |       66 |        4 |       18 |        4 |     90% |93, 99, 105, 145 |
| diytracker/services/acts.py              |      363 |       15 |      166 |       20 |     93% |196, 200, 388, 395, 405, 425, 503, 504-\>508, 556, 573-\>580, 659, 661, 668-\>670, 685, 687, 690, 691-\>694, 712, 735, 745-\>737 |
| diytracker/services/analytics.py         |      180 |       10 |       46 |        2 |     95% |112-113, 172-175, 181-184, 302 |
| diytracker/services/archive.py           |       32 |        2 |        4 |        0 |     94% |     80-81 |
| diytracker/services/audit.py             |        8 |        0 |        2 |        0 |    100% |           |
| diytracker/services/auth.py              |       34 |        0 |       10 |        0 |    100% |           |
| diytracker/services/bands.py             |      306 |       20 |      144 |       17 |     92% |213, 229, 248, 274, 276, 293, 297-\>289, 301, 311-\>289, 327, 359, 383, 402, 419, 427-\>430, 431, 567-573, 617-\>622 |
| diytracker/services/cache.py             |        7 |        0 |        0 |        0 |    100% |           |
| diytracker/services/calendar\_image.py   |      232 |       30 |       92 |       14 |     83% |48-57, 101-\>99, 108-\>107, 110, 122-\>121, 124, 156-158, 175-187, 248, 253, 315-316, 336, 340-\>348, 342-\>344 |
| diytracker/services/cantons.py           |       35 |        2 |       10 |        2 |     91% |    41, 61 |
| diytracker/services/contact.py           |        6 |        0 |        0 |        0 |    100% |           |
| diytracker/services/db\_stats.py         |       61 |        0 |       12 |        0 |    100% |           |
| diytracker/services/errors.py            |        1 |        0 |        0 |        0 |    100% |           |
| diytracker/services/event\_dedup.py      |       48 |        2 |       14 |        2 |     94% |53-\>51, 61-\>63, 85-86 |
| diytracker/services/event\_views.py      |       61 |        2 |       18 |        0 |     97% |     65-66 |
| diytracker/services/events.py            |      100 |        1 |       22 |        1 |     98% |       195 |
| diytracker/services/flyer\_extract.py    |      119 |        1 |       18 |        0 |     99% |       279 |
| diytracker/services/genre\_catalog.py    |      277 |        6 |       98 |       10 |     96% |334-\>329, 366-\>360, 540, 557, 587, 589-\>597, 667, 669, 694, 726-\>728 |
| diytracker/services/genres.py            |       45 |        0 |       12 |        2 |     96% |45-\>47, 61-\>47 |
| diytracker/services/human\_traffic.py    |      147 |        6 |       46 |        2 |     96% |141-142, 144, 218, 221-222 |
| diytracker/services/i18n.py              |       32 |        2 |        8 |        0 |     95% |     29-30 |
| diytracker/services/ics.py               |       89 |        6 |       38 |       13 |     85% |93, 103, 104-\>106, 133, 135-\>137, 143-\>145, 145-\>147, 147-\>149, 150, 153, 174-\>176, 178, 180-\>182 |
| diytracker/services/ingest.py            |       80 |        1 |       28 |        1 |     98% |        96 |
| diytracker/services/ingest\_dedup.py     |       78 |        2 |       32 |        3 |     95% |139, 185-\>181, 276 |
| diytracker/services/labels.py            |      138 |        5 |       50 |        7 |     94% |83, 98, 100, 133-\>137, 139-140, 142-\>145, 145-\>148 |
| diytracker/services/limits.py            |        7 |        1 |        0 |        0 |     86% |        15 |
| diytracker/services/mail.py              |       33 |        0 |        6 |        0 |    100% |           |
| diytracker/services/notifications.py     |       16 |        0 |        2 |        0 |    100% |           |
| diytracker/services/page\_texts.py       |       13 |        0 |        0 |        0 |    100% |           |
| diytracker/services/page\_views.py       |       66 |        1 |       18 |        1 |     98% |       106 |
| diytracker/services/queue\_approval.py   |      108 |        0 |       26 |        1 |     99% | 109-\>112 |
| diytracker/services/queue\_review.py     |       73 |        2 |       10 |        2 |     95% |  109, 111 |
| diytracker/services/redirects.py         |       16 |        0 |        6 |        0 |    100% |           |
| diytracker/services/scrape\_detection.py |      156 |       16 |       62 |        9 |     86% |129, 143, 173, 194, 212, 229-232, 243-245, 247, 251, 269-271 |
| diytracker/services/scrape\_events.py    |      540 |       64 |      264 |       68 |     81% |126, 180, 241-\>246, 332, 334-\>352, 340-\>352, 342-\>352, 352-\>328, 358-361, 362-\>431, 400, 406-\>412, 408-\>407, 410-\>407, 415-\>431, 419-\>418, 424-\>431, 440, 445-\>449, 451-\>454, 458-\>493, 479-\>493, 489-490, 496-\>510, 501-\>510, 503-\>510, 512-\>530, 515-\>517, 517-\>519, 519-\>525, 522-\>524, 532-\>543, 535-\>537, 577-\>584, 587-\>592, 589-\>587, 592-\>597, 594-\>597, 599-\>604, 605-\>610, 607-\>605, 610-\>632, 616-\>632, 626-627, 634-\>655, 641, 647-\>649, 652-654, 657-\>662, 670-\>672, 674-\>664, 678-\>682, 684-\>688, 686-\>688, 689-\>693, 695-\>700, 698-\>696, 701-\>707, 708-\>713, 710-\>708, 714-\>718, 747, 778, 787-791, 809-\>811, 825, 827, 830-831, 862-\>865, 881-884, 947-998, 1002 |
| diytracker/services/scraper.py           |      179 |       19 |       34 |        5 |     89% |51, 57-59, 94-95, 253-258, 291, 294-296, 298, 310, 374 |
| diytracker/services/search.py            |       37 |        0 |       10 |        0 |    100% |           |
| diytracker/services/seasonal.py          |        9 |        0 |        2 |        0 |    100% |           |
| diytracker/services/security.py          |       39 |        0 |        6 |        1 |     98% | 133-\>140 |
| diytracker/services/seo.py               |      160 |        4 |       72 |       14 |     92% |201-\>205, 243, 264, 265-\>267, 267-\>269, 269-\>271, 289, 314-\>317, 321-\>324, 325, 339-\>341, 341-\>343, 343-\>346, 388-\>391 |
| diytracker/services/suspect\_report.py   |      120 |        3 |       28 |        5 |     95% |80, 83, 100, 105-\>97, 173-\>179 |
| diytracker/services/tags.py              |      121 |        1 |       38 |        2 |     98% |204, 247-\>249 |
| diytracker/services/transaction.py       |       31 |        0 |        4 |        0 |    100% |           |
| diytracker/services/uploads.py           |      123 |        5 |       38 |        3 |     94% |79, 121-123, 162, 223-\>221 |
| diytracker/services/venue.py             |      234 |        1 |      104 |        4 |     99% |65-\>69, 142, 153-\>149, 217-\>190 |
| diytracker/services/venue\_parsers.py    |      519 |      168 |      214 |       31 |     66% |75, 109, 128-129, 146-147, 218, 224, 265, 268, 309-311, 313, 354-355, 357, 394-395, 397, 436-440, 442, 475-476, 479-481, 502, 506, 510, 551-552, 554, 586, 592-593, 595, 627, 630-631, 634-641, 673, 676, 679-680, 682, 714, 717-718, 720, 725-726, 769, 772, 778-779, 818, 821-822, 824, 862, 872-894, 925-962, 974-979, 990-1008, 1026-1058, 1062 |
| diytracker/services/venue\_sources.py    |       40 |        0 |        0 |        0 |    100% |           |
| diytracker/utils.py                      |       71 |        1 |       26 |        1 |     98% |       542 |
| **TOTAL**                                | **8174** |  **711** | **2404** |  **308** | **89%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/lucaggett/diytracker/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/lucaggett/diytracker/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/lucaggett/diytracker/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/lucaggett/diytracker/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Flucaggett%2Fdiytracker%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/lucaggett/diytracker/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.