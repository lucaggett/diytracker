# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/lucaggett/diytracker/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                        |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|-------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| diytracker/\_\_init\_\_.py                  |        0 |        0 |        0 |        0 |    100% |           |
| diytracker/app.py                           |      134 |       15 |       14 |        3 |     82% |61-65, 74-75, 114, 151-152, 161-162, 196-198 |
| diytracker/blueprints/\_\_init\_\_.py       |        0 |        0 |        0 |        0 |    100% |           |
| diytracker/blueprints/admin.py              |      772 |       78 |      164 |       29 |     87% |142, 147-154, 282, 344, 348-349, 386-387, 390, 404-407, 426, 511, 560-\>565, 609-\>625, 611, 669-681, 692-695, 803, 857-\>849, 866-\>870, 900-901, 930-931, 943-945, 946-\>949, 956-967, 974-980, 1017-\>1015, 1041-1043, 1074-\>1076, 1086-1087, 1127-1128, 1164-1165, 1169, 1182, 1256, 1296, 1320-1326, 1345, 1432, 1442-\>1444, 1453, 1461-\>1463 |
| diytracker/blueprints/api.py                |       86 |        1 |       18 |        0 |     99% |        41 |
| diytracker/blueprints/auth.py               |       54 |        5 |       18 |        3 |     86% |71, 76-78, 80 |
| diytracker/blueprints/band.py               |       80 |        5 |       24 |        5 |     90% |38, 50, 69, 162, 166 |
| diytracker/blueprints/promoter.py           |      166 |        5 |       34 |        4 |     96% |82, 180, 261-262, 296 |
| diytracker/blueprints/public.py             |      542 |        8 |      148 |        3 |     98% |308-310, 433, 598-\>600, 1134-1136, 1451 |
| diytracker/blueprints/submissions.py        |      296 |       18 |       74 |        7 |     93% |119-\>121, 205-206, 249-250, 300, 318, 374, 382-384, 462, 502, 506-508, 525-\>535, 531-533 |
| diytracker/cli.py                           |      399 |      146 |      114 |        8 |     64% |64, 75-88, 127, 143-150, 172, 205-226, 280-\>288, 335-343, 350-412, 455, 474, 511-512, 552-687, 715, 749, 756-758 |
| diytracker/config.py                        |       60 |       16 |        4 |        0 |     72% |23, 83-107 |
| diytracker/forms.py                         |      224 |        0 |        2 |        0 |    100% |           |
| diytracker/models.py                        |      401 |       16 |        4 |        1 |     96% |50-\>exit, 138, 246, 392, 420, 441, 475, 508, 540, 650, 749, 765, 784, 801, 823, 844, 869 |
| diytracker/paths.py                         |       13 |        0 |        2 |        0 |    100% |           |
| diytracker/services/\_\_init\_\_.py         |        0 |        0 |        0 |        0 |    100% |           |
| diytracker/services/abuse.py                |       23 |        3 |        8 |        2 |     84% | 54, 65-66 |
| diytracker/services/accounts.py             |       66 |        4 |       18 |        4 |     90% |93, 99, 105, 145 |
| diytracker/services/acts.py                 |      378 |       15 |      170 |       20 |     94% |225, 229, 417, 424, 434, 454, 532, 533-\>537, 595, 612-\>619, 698, 700, 707-\>709, 724, 726, 729, 730-\>733, 751, 774, 784-\>776 |
| diytracker/services/analytics.py            |      180 |       10 |       46 |        2 |     95% |112-113, 172-175, 181-184, 302 |
| diytracker/services/archive.py              |       32 |        2 |        4 |        0 |     94% |     80-81 |
| diytracker/services/audit.py                |        8 |        0 |        2 |        0 |    100% |           |
| diytracker/services/auth.py                 |       34 |        0 |       10 |        0 |    100% |           |
| diytracker/services/bands.py                |      328 |       23 |      156 |       17 |     91% |214, 230, 249, 275, 277, 294, 298-\>290, 302, 312-\>290, 328, 360, 384, 403, 428-\>431, 432, 568-577, 595, 614 |
| diytracker/services/cache.py                |        7 |        0 |        0 |        0 |    100% |           |
| diytracker/services/calendar\_image.py      |      232 |       40 |       92 |       15 |     79% |48-57, 101-\>99, 108-\>107, 110, 122-\>121, 124, 156-158, 175-187, 200-207, 248, 253, 297-298, 315-316, 336, 340-\>348, 342-\>344 |
| diytracker/services/calendars.py            |       17 |        0 |        4 |        1 |     95% | 181-\>183 |
| diytracker/services/cantons.py              |       35 |        2 |       10 |        2 |     91% |    41, 61 |
| diytracker/services/cities.py               |       49 |        0 |       14 |        0 |    100% |           |
| diytracker/services/contact.py              |        6 |        0 |        0 |        0 |    100% |           |
| diytracker/services/data\_cleanup.py        |       50 |        2 |       18 |        4 |     91% |66, 78-\>86, 87, 94-\>68 |
| diytracker/services/db\_stats.py            |       61 |        0 |       12 |        0 |    100% |           |
| diytracker/services/dev\_seed.py            |       57 |        1 |       18 |        1 |     97% |       178 |
| diytracker/services/errors.py               |        1 |        0 |        0 |        0 |    100% |           |
| diytracker/services/event\_dedup.py         |       48 |        2 |       14 |        2 |     94% |53-\>51, 61-\>63, 85-86 |
| diytracker/services/event\_views.py         |       61 |        2 |       18 |        0 |     97% |     65-66 |
| diytracker/services/events.py               |      133 |        3 |       36 |        4 |     96% |40, 65-\>72, 83, 259 |
| diytracker/services/flyer\_extract.py       |      119 |        1 |       18 |        0 |     99% |       279 |
| diytracker/services/genre\_catalog.py       |      277 |        6 |       98 |       10 |     96% |334-\>329, 366-\>360, 540, 557, 587, 589-\>597, 667, 669, 694, 726-\>728 |
| diytracker/services/genres.py               |       45 |        0 |       12 |        2 |     96% |45-\>47, 61-\>47 |
| diytracker/services/help\_tasks.py          |       56 |        0 |       12 |        1 |     99% | 182-\>184 |
| diytracker/services/human\_traffic.py       |      147 |        6 |       46 |        2 |     96% |141-142, 144, 218, 221-222 |
| diytracker/services/i18n.py                 |       43 |        3 |       12 |        1 |     93% | 41, 50-51 |
| diytracker/services/ics.py                  |       90 |        6 |       38 |       13 |     85% |93, 103, 104-\>106, 133, 135-\>137, 143-\>145, 145-\>147, 148-\>150, 151, 154, 175-\>177, 179, 181-\>183 |
| diytracker/services/ingest.py               |       80 |        1 |       28 |        1 |     98% |        96 |
| diytracker/services/ingest\_dedup.py        |       78 |        2 |       32 |        3 |     95% |139, 185-\>181, 276 |
| diytracker/services/labels.py               |      138 |        5 |       50 |        7 |     94% |83, 98, 100, 133-\>137, 139-140, 142-\>145, 145-\>148 |
| diytracker/services/limits.py               |        7 |        1 |        0 |        0 |     86% |        15 |
| diytracker/services/mail.py                 |       33 |        0 |        6 |        0 |    100% |           |
| diytracker/services/notifications.py        |       16 |        0 |        2 |        0 |    100% |           |
| diytracker/services/page\_texts.py          |       13 |        0 |        0 |        0 |    100% |           |
| diytracker/services/page\_views.py          |       66 |        1 |       18 |        1 |     98% |       107 |
| diytracker/services/queue\_approval.py      |      108 |        0 |       26 |        1 |     99% | 109-\>112 |
| diytracker/services/queue\_review.py        |       73 |        2 |       10 |        2 |     95% |  109, 111 |
| diytracker/services/redirects.py            |       16 |        0 |        6 |        0 |    100% |           |
| diytracker/services/scrape\_detection.py    |      156 |       16 |       62 |        9 |     86% |129, 143, 173, 194, 212, 229-232, 243-245, 247, 251, 269-271 |
| diytracker/services/scrape\_events.py       |      540 |       64 |      264 |       68 |     81% |126, 180, 241-\>246, 332, 334-\>352, 340-\>352, 342-\>352, 352-\>328, 358-361, 362-\>431, 400, 406-\>412, 408-\>407, 410-\>407, 415-\>431, 419-\>418, 424-\>431, 440, 445-\>449, 451-\>454, 458-\>493, 479-\>493, 489-490, 496-\>510, 501-\>510, 503-\>510, 512-\>530, 515-\>517, 517-\>519, 519-\>525, 522-\>524, 532-\>543, 535-\>537, 577-\>584, 587-\>592, 589-\>587, 592-\>597, 594-\>597, 599-\>604, 605-\>610, 607-\>605, 610-\>632, 616-\>632, 626-627, 634-\>655, 641, 647-\>649, 652-654, 657-\>662, 670-\>672, 674-\>664, 678-\>682, 684-\>688, 686-\>688, 689-\>693, 695-\>700, 698-\>696, 701-\>707, 708-\>713, 710-\>708, 714-\>718, 747, 778, 787-791, 809-\>811, 825, 827, 830-831, 862-\>865, 881-884, 947-998, 1002 |
| diytracker/services/scraper.py              |      179 |       19 |       34 |        5 |     89% |51, 57-59, 94-95, 253-258, 291, 294-296, 298, 310, 374 |
| diytracker/services/search.py               |       37 |        0 |       10 |        0 |    100% |           |
| diytracker/services/seasonal.py             |        9 |        0 |        2 |        0 |    100% |           |
| diytracker/services/security.py             |       39 |        0 |        6 |        1 |     98% | 133-\>140 |
| diytracker/services/seo.py                  |      170 |        5 |       78 |       15 |     92% |205-\>209, 254, 275, 276-\>278, 278-\>280, 280-\>282, 300, 325-\>328, 332-\>335, 336, 350-\>352, 352-\>354, 354-\>357, 395, 410-\>413 |
| diytracker/services/suspect\_report.py      |      120 |        3 |       28 |        5 |     95% |80, 83, 100, 105-\>97, 173-\>179 |
| diytracker/services/tags.py                 |      121 |        1 |       38 |        2 |     98% |204, 247-\>249 |
| diytracker/services/transaction.py          |       31 |        0 |        4 |        0 |    100% |           |
| diytracker/services/uploads.py              |      123 |        5 |       38 |        3 |     94% |79, 121-123, 162, 223-\>221 |
| diytracker/services/venue.py                |      258 |        1 |      114 |        4 |     99% |75-\>79, 178, 189-\>185, 253-\>226 |
| diytracker/services/venue\_accessibility.py |       53 |        5 |       26 |        4 |     86% |54, 56, 58-59, 63 |
| diytracker/services/venue\_geocode.py       |       46 |        5 |       14 |        2 |     88% |61-74, 81, 85 |
| diytracker/services/venue\_pages.py         |       58 |        1 |       18 |        1 |     97% |       121 |
| diytracker/services/venue\_parsers.py       |      519 |      168 |      214 |       31 |     66% |75, 109, 128-129, 146-147, 218, 224, 265, 268, 309-311, 313, 354-355, 357, 394-395, 397, 436-440, 442, 475-476, 479-481, 502, 506, 510, 551-552, 554, 586, 592-593, 595, 627, 630-631, 634-641, 673, 676, 679-680, 682, 714, 717-718, 720, 725-726, 769, 772, 778-779, 818, 821-822, 824, 862, 872-894, 925-962, 974-979, 990-1008, 1026-1058, 1062 |
| diytracker/services/venue\_profiles.py      |       82 |        1 |       28 |        1 |     98% |       122 |
| diytracker/services/venue\_sources.py       |       40 |        0 |        0 |        0 |    100% |           |
| diytracker/utils.py                         |      135 |        1 |       62 |        1 |     99% |       551 |
| **TOTAL**                                   | **9154** |  **751** | **2724** |  **333** | **90%** |           |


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