# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/itsOmidKarami/kraft/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                             |    Stmts |     Miss |   Cover |   Missing |
|------------------------------------------------- | -------: | -------: | ------: | --------: |
| src/kraft/\_\_init\_\_.py                        |        0 |        0 |    100% |           |
| src/kraft/\_\_main\_\_.py                        |        4 |        4 |      0% |       1-6 |
| src/kraft/acp/\_\_init\_\_.py                    |        0 |        0 |    100% |           |
| src/kraft/acp/asks.py                            |      108 |        2 |     98% |     43-44 |
| src/kraft/acp/claude\_driver.py                  |      380 |      206 |     46% |83-88, 160, 167-172, 189-191, 194-224, 265-266, 341-342, 364-384, 390-402, 405-409, 412-424, 427-431, 436-454, 457-461, 464-465, 470-479, 482-484, 488-501, 504-573, 577-578 |
| src/kraft/acp/client.py                          |      965 |      144 |     85% |85, 136, 141, 147-159, 188, 266, 293-295, 325-327, 329, 331, 346-348, 351, 372, 380, 535-542, 547-548, 562, 586, 593-597, 722, 818-819, 839-840, 907, 912, 917-924, 935-936, 948, 951, 954, 958, 1006, 1010, 1050, 1059-1060, 1083, 1120-1122, 1129-1136, 1200-1204, 1218-1224, 1233-1234, 1240-1241, 1250, 1265-1274, 1328, 1333, 1351, 1366, 1372, 1397, 1399, 1404, 1407-1408, 1419-1420, 1435-1441, 1445, 1452, 1466-1479, 1482-1485, 1489-1494, 1498-1499 |
| src/kraft/acp/conformance.py                     |      206 |       20 |     90% |73, 191, 304-327 |
| src/kraft/acp/control.py                         |       54 |       40 |     26% |25-27, 30-35, 39-47, 51-55, 62-80 |
| src/kraft/acp/entry.py                           |       59 |        0 |    100% |           |
| src/kraft/acp/launch.py                          |       70 |        0 |    100% |           |
| src/kraft/acp/log.py                             |       72 |        0 |    100% |           |
| src/kraft/acp/probe.py                           |       83 |       10 |     88% |54, 56, 59-63, 65, 74, 118, 121-122 |
| src/kraft/acp/spec.py                            |       40 |        0 |    100% |           |
| src/kraft/acp/tools.py                           |       45 |        0 |    100% |           |
| src/kraft/acp/wire.py                            |       39 |        1 |     97% |        64 |
| src/kraft/adapters/\_\_init\_\_.py               |        0 |        0 |    100% |           |
| src/kraft/adapters/agent.py                      |      494 |       20 |     96% |466, 587-588, 878, 956-959, 1035-1038, 1257, 1477-1478, 1510-1516 |
| src/kraft/adapters/artifact\_notes.py            |        2 |        0 |    100% |           |
| src/kraft/adapters/beads.py                      |       64 |       20 |     69% |61, 94-100, 134, 137-138, 194-202 |
| src/kraft/adapters/forge/\_\_init\_\_.py         |       10 |        0 |    100% |           |
| src/kraft/adapters/forge/api\_account.py         |       82 |        2 |     98% |    46, 49 |
| src/kraft/adapters/forge/ci.py                   |       53 |        0 |    100% |           |
| src/kraft/adapters/forge/credentials.py          |      316 |       19 |     94% |98-99, 144-145, 157-158, 175-176, 178, 237, 259, 284, 293, 412, 437-439, 458-459 |
| src/kraft/adapters/forge/gh.py                   |      605 |       28 |     95% |780, 826, 839, 924, 939-940, 949, 981-982, 1050-1052, 1161, 1184, 1203, 1235-1236, 1249-1250, 1301, 1374-1375, 1408, 1457, 1477-1478, 1497-1498 |
| src/kraft/adapters/forge/git.py                  |      293 |       14 |     95% |275-276, 293-294, 317-318, 351-352, 416-418, 613-620, 1019 |
| src/kraft/adapters/forge/git\_auth.py            |      183 |        1 |     99% |       276 |
| src/kraft/adapters/forge/github\_api.py          |       27 |        0 |    100% |           |
| src/kraft/adapters/forge/github\_queries.py      |      108 |        6 |     94% |100, 115, 127, 144-145, 151 |
| src/kraft/adapters/forge/gitlab\_api.py          |       11 |        0 |    100% |           |
| src/kraft/adapters/forge/glab.py                 |      663 |       28 |     96% |397, 409, 411, 586, 685-686, 769, 807-808, 906, 919, 964-965, 1057, 1143, 1234-1235, 1280, 1290-1291, 1293, 1346, 1363, 1430-1431, 1561, 1604-1605 |
| src/kraft/adapters/forge/http.py                 |      190 |        3 |     98% |80-81, 358 |
| src/kraft/adapters/forge/models.py               |      525 |        3 |     99% |1130, 1145, 1257 |
| src/kraft/adapters/forge/mr.py                   |      178 |       12 |     93% |95, 161-169, 359-362, 434, 442 |
| src/kraft/adapters/forge/open\_threads.py        |       67 |        4 |     94% |101-103, 120 |
| src/kraft/adapters/forge/probe.py                |      189 |        7 |     96% |71, 73, 112, 193, 206, 305-306 |
| src/kraft/adapters/forge/replies/\_\_init\_\_.py |        0 |        0 |    100% |           |
| src/kraft/adapters/forge/replies/body.py         |      264 |        6 |     98% |90, 96, 111, 120, 168, 372 |
| src/kraft/adapters/forge/replies/facts.py        |       53 |        0 |    100% |           |
| src/kraft/adapters/forge/replies/gate.py         |       99 |        4 |     96% |107, 140, 152, 200 |
| src/kraft/adapters/forge/replies/owed.py         |       34 |        0 |    100% |           |
| src/kraft/adapters/forge/replies/record.py       |       80 |        1 |     99% |       123 |
| src/kraft/adapters/forge/replies/send.py         |      152 |        7 |     95% |228-229, 246, 250-252, 255 |
| src/kraft/adapters/forge/run.py                  |     1221 |       39 |     97% |217-218, 421, 436-437, 747, 815, 899-901, 919, 1062-1066, 1130, 1437, 1882, 2131-2132, 2193-2195, 2225, 2363-2364, 2376, 2617-2618, 2668-2679, 3545, 3664-3670, 3699 |
| src/kraft/adapters/forge/settle.py               |       95 |        0 |    100% |           |
| src/kraft/adapters/forge/transport.py            |      141 |        5 |     96% |142-143, 181, 223, 274 |
| src/kraft/adapters/hook\_install.py              |      250 |       12 |     95% |91, 186-189, 265-266, 291-292, 345-346, 416 |
| src/kraft/adapters/launched.py                   |      144 |        0 |    100% |           |
| src/kraft/adapters/profiles.py                   |       65 |        3 |     95% |103-104, 109 |
| src/kraft/adapters/subprocess.py                 |      693 |       25 |     96% |239, 413-414, 709, 784, 830-831, 927-928, 1098, 1100, 1143-1144, 1150-1151, 1658, 1660, 1671, 1687, 1706-1707, 1803-1804, 1933-1934 |
| src/kraft/addons/\_\_init\_\_.py                 |        0 |        0 |    100% |           |
| src/kraft/addons/builtin.py                      |      195 |        2 |     99% |   40, 197 |
| src/kraft/addons/config.py                       |      153 |        3 |     98% |152, 154, 166 |
| src/kraft/addons/drift.py                        |       89 |        6 |     93% |93-94, 109-110, 141-142 |
| src/kraft/addons/fetch.py                        |      326 |       16 |     95% |100-101, 196, 222-223, 265, 269, 409, 433, 525-526, 531-536 |
| src/kraft/addons/flow.py                         |      105 |        5 |     95% |96, 98, 100, 136-137 |
| src/kraft/addons/harnesses.py                    |       62 |        3 |     95% | 39-40, 42 |
| src/kraft/addons/inherit.py                      |      350 |        7 |     98% |69-70, 346, 433, 513, 520, 635 |
| src/kraft/addons/load.py                         |      513 |       32 |     94% |109, 204, 272-273, 519-520, 603-604, 796-797, 826-827, 871, 879-880, 940-941, 965, 970, 992-993, 995, 998-999, 1001, 1008-1009, 1025, 1052-1053, 1082-1083 |
| src/kraft/addons/manifest.py                     |      213 |        9 |     96% |122, 142, 148-150, 221, 258, 319-320 |
| src/kraft/addons/repo\_library.py                |      380 |       20 |     95% |88-89, 109, 115, 131-132, 225-226, 299-300, 314, 327, 345, 409-410, 429-430, 609-610, 665 |
| src/kraft/addons/review.py                       |      315 |        9 |     97% |148-149, 198-199, 269, 387-390 |
| src/kraft/addons/update.py                       |      939 |       31 |     97% |110, 314-315, 333-334, 362-363, 386-387, 600, 639-640, 689-690, 838, 901-902, 1068-1069, 1137, 1143, 1331-1333, 1412-1413, 1623, 1640, 1649, 1739, 1877 |
| src/kraft/agent\_setup.py                        |      214 |        6 |     97% |303, 340, 380-381, 393, 397 |
| src/kraft/analytics.py                           |      283 |        7 |     98% |69-70, 191, 197, 508-510 |
| src/kraft/answers.py                             |      132 |        3 |     98% |206, 209, 290 |
| src/kraft/api/\_\_init\_\_.py                    |       54 |        0 |    100% |           |
| src/kraft/api/apidocs.py                         |       24 |        0 |    100% |           |
| src/kraft/api/config\_check.py                   |      513 |       39 |     92% |213, 228-229, 303, 339-340, 350-351, 377, 380-381, 456-457, 459, 476-477, 504, 543, 618-621, 646, 799-800, 822-823, 825, 850-851, 866-867, 978-979, 998, 1020-1023, 1026-1027 |
| src/kraft/api/deps.py                            |      717 |       32 |     96% |109-110, 211-212, 218, 289-290, 884, 1076, 1079-1081, 1213, 1229, 1231, 1276-1277, 1305-1306, 1348-1349, 1358-1359, 1368-1369, 1508-1509, 1544, 1547, 1550, 1578-1579 |
| src/kraft/api/item\_ids.py                       |       26 |        0 |    100% |           |
| src/kraft/api/perimeter.py                       |      133 |        2 |     98% |  271, 426 |
| src/kraft/api/routes/\_\_init\_\_.py             |        0 |        0 |    100% |           |
| src/kraft/api/routes/admin.py                    |       88 |        1 |     99% |       138 |
| src/kraft/api/routes/agents.py                   |      221 |       18 |     92% |64, 70, 117-118, 122-126, 156-157, 182-183, 209, 224-225, 302-303, 402, 407 |
| src/kraft/api/routes/artifacts.py                |      324 |       15 |     95% |166, 210-211, 246-247, 370-377, 424-425, 486, 515, 687 |
| src/kraft/api/routes/asks.py                     |       34 |        0 |    100% |           |
| src/kraft/api/routes/auth.py                     |       74 |        0 |    100% |           |
| src/kraft/api/routes/board.py                    |      551 |        4 |     99% |740-741, 1221, 1224 |
| src/kraft/api/routes/check.py                    |       20 |        0 |    100% |           |
| src/kraft/api/routes/drafts.py                   |      321 |       10 |     97% |273, 289, 306, 366-367, 373, 389, 406, 460, 576 |
| src/kraft/api/routes/forge\_reads.py             |       74 |        0 |    100% |           |
| src/kraft/api/routes/forges.py                   |      252 |        5 |     98% |98-99, 194, 308, 313 |
| src/kraft/api/routes/gates.py                    |      273 |       17 |     94% |155, 158, 177, 273, 443-444, 542-543, 571-572, 626, 644, 685, 688, 695, 718-719 |
| src/kraft/api/routes/harnesses.py                |      101 |        1 |     99% |       281 |
| src/kraft/api/routes/kraft\_default.py           |        7 |        0 |    100% |           |
| src/kraft/api/routes/lifecycle.py                |     1743 |       99 |     94% |302, 305-306, 311-312, 419, 436, 538, 551, 635-638, 659-660, 681, 843, 892-893, 944, 1233, 1300, 1347-1358, 1395-1396, 1491, 1511, 1608, 1650-1651, 1661, 1742, 1762, 1884-1885, 1907, 1959, 2058, 2105, 2289, 2322, 2329, 2333, 2415, 2433, 2542-2543, 2616, 2786, 2796, 2848, 2853-2854, 2870, 2973, 3079-3080, 3090, 3189-3190, 3240-3241, 3243, 3356, 3425, 3480-3483, 3497-3499, 3531-3532, 3550-3554, 3639-3640, 3642, 3684, 3691-3695, 3845, 3911, 3921, 3935-3936, 4003, 4014-4016, 4026 |
| src/kraft/api/routes/one\_off.py                 |       48 |        0 |    100% |           |
| src/kraft/api/routes/one\_off\_editor.py         |       86 |        1 |     99% |       119 |
| src/kraft/api/routes/repos.py                    |      427 |       21 |     95% |114-115, 142-143, 283, 353-354, 365, 431-432, 462, 479-480, 558-559, 734-735, 894-895, 920-921 |
| src/kraft/api/routes/review.py                   |      367 |       14 |     96% |86, 90, 101, 164, 205, 237, 278, 280, 291, 355, 549, 594-595, 694 |
| src/kraft/api/routes/search.py                   |      158 |       11 |     93% |50-51, 85-88, 91, 138, 151-152, 191-192, 253 |
| src/kraft/api/routes/sessions.py                 |      280 |       21 |     92% |180, 234, 408-416, 498, 556-558, 584-586, 602-604, 610, 615 |
| src/kraft/api/routes/settings.py                 |      502 |       29 |     94% |102-103, 147-148, 260-261, 270-271, 290-291, 375, 403-404, 570-573, 576, 620-621, 684-687, 690-691, 728-729, 791-792, 807-808, 842 |
| src/kraft/api/routes/storage.py                  |       51 |        0 |    100% |           |
| src/kraft/api/routes/timeline.py                 |       34 |        0 |    100% |           |
| src/kraft/api/routes/work\_items.py              |      614 |       38 |     94% |203, 352-353, 624-627, 750-768, 861, 863-864, 1010, 1032-1033, 1272, 1291, 1310, 1329-1330, 1478-1479, 1556-1557, 1562 |
| src/kraft/api/routes/workers.py                  |      244 |       14 |     94% |79-80, 105-106, 143, 155, 184-185, 201-205, 238, 307 |
| src/kraft/api/schemas.py                         |      191 |        0 |    100% |           |
| src/kraft/api/startup.py                         |      353 |       18 |     95% |347-348, 425-426, 441-442, 447-448, 471-472, 480-481, 509-512, 529-530, 692-693 |
| src/kraft/apply.py                               |      176 |        8 |     95% |73, 100-101, 168-169, 248-249, 287 |
| src/kraft/archive.py                             |       61 |        7 |     89% |61-63, 112-115 |
| src/kraft/asks.py                                |      170 |        4 |     98% |69, 143-144, 226 |
| src/kraft/auth.py                                |       75 |        8 |     89% |44, 48, 50-51, 96-99 |
| src/kraft/auto\_escalate\_delay.py               |       54 |        5 |     91% |72, 192-195 |
| src/kraft/automated\_review.py                   |       52 |        3 |     94% |37, 83, 122 |
| src/kraft/builtins.py                            |      894 |       48 |     95% |157, 249, 331, 454, 468, 533, 550, 558, 629-630, 650-651, 906, 1029-1030, 1165, 1184, 1242-1243, 1353-1354, 1568, 1687, 1722-1724, 1742-1743, 1831, 1837-1840, 1896-1897, 1909-1910, 1942-1943, 1986-1987, 2000, 2020-2021, 2036-2037, 2653-2656 |
| src/kraft/cap\_levels.py                         |       59 |        0 |    100% |           |
| src/kraft/capabilities.py                        |       40 |        3 |     92% | 79-80, 83 |
| src/kraft/caps.py                                |      359 |       17 |     95% |143, 382, 416, 427, 455, 584, 663, 703-705, 756, 759, 817, 830-833 |
| src/kraft/carried.py                             |      154 |        6 |     96% |110, 113, 164-167 |
| src/kraft/channel.py                             |      108 |        9 |     92% |167, 169, 196, 203-210 |
| src/kraft/chat\_view.py                          |      185 |        7 |     96% |77, 104-113, 126-127, 131, 150 |
| src/kraft/ci\_reruns.py                          |       34 |        0 |    100% |           |
| src/kraft/cli/\_\_init\_\_.py                    |       62 |       12 |     81% |111-117, 150-157, 164 |
| src/kraft/cli/addon.py                           |      646 |       34 |     95% |173-174, 189, 211, 226-227, 230, 263, 270, 272-273, 307, 320-328, 585, 590, 618, 703, 740-741, 743, 747, 771, 803, 806-807, 937-938, 963-964, 1009, 1019-1020, 1025 |
| src/kraft/cli/admin.py                           |     1185 |      107 |     91% |113, 233, 245-246, 256-260, 276, 331, 367-368, 463-464, 472, 486, 601, 734, 761, 891-892, 984-985, 1037-1039, 1058-1059, 1180-1183, 1331-1332, 1444, 1517-1518, 1538, 1551-1552, 1554, 1564-1565, 1570, 1573, 1578-1581, 1585-1588, 1599-1600, 1615-1616, 1633-1634, 1643-1644, 1650-1654, 1681-1683, 1695, 1706-1711, 1723-1729, 1768-1769, 1802-1803, 1890-1892, 1896-1916, 1959, 2062, 2085-2087, 2145, 2159-2163, 2206, 2212 |
| src/kraft/cli/agent.py                           |      169 |       21 |     88% |36, 45, 116, 123-124, 130, 135, 160, 163-165, 172, 194, 219-235, 244-245, 262-264 |
| src/kraft/cli/common.py                          |       27 |        0 |    100% |           |
| src/kraft/cli/forge.py                           |      220 |       15 |     93% |69, 82, 109, 111, 118, 131-132, 158, 198, 222, 272, 274-276, 290 |
| src/kraft/cli/item.py                            |      537 |       14 |     97% |38, 286, 379-380, 507, 520, 618-625, 629, 711-712, 725, 784 |
| src/kraft/cli/repo.py                            |      577 |       28 |     95% |143, 151, 176, 189-190, 215, 247, 249, 349, 384, 445, 512, 546, 557, 594, 655, 676, 690, 730-731, 746, 754, 812-818, 886-887 |
| src/kraft/cli/takeover\_exit.py                  |       38 |        0 |    100% |           |
| src/kraft/cli/templates.py                       |      112 |        1 |     99% |       157 |
| src/kraft/cli/verify.py                          |      196 |        8 |     96% |134, 269-272, 299, 315, 322 |
| src/kraft/cli/view.py                            |      378 |       10 |     97% |120, 186, 372, 394, 404, 514-515, 551-557 |
| src/kraft/cli/worker.py                          |      211 |       41 |     81% |89, 193, 196-219, 223-233, 237-248, 252-254, 259 |
| src/kraft/client/\_\_init\_\_.py                 |        5 |        0 |    100% |           |
| src/kraft/client/actions.py                      |      328 |       40 |     88% |77, 132, 170, 209, 227, 266, 279, 368, 370, 408, 477, 502, 504, 506, 513-514, 543, 552-556, 635-636, 684, 727, 768, 785, 813, 878, 901, 906-909, 914, 920, 1031, 1098, 1114 |
| src/kraft/client/context.py                      |       72 |        3 |     96% | 65-66, 84 |
| src/kraft/client/reads.py                        |      257 |       13 |     95% |370, 374, 518, 573, 738-739, 744, 749, 756, 767-768, 775, 780 |
| src/kraft/client/remote.py                       |      110 |        7 |     94% |126-128, 175-181 |
| src/kraft/client/transport.py                    |      182 |        5 |     97% |257, 372-373, 386-387 |
| src/kraft/config.py                              |      848 |       21 |     98% |112, 135, 192-194, 210-212, 263-264, 322-323, 486, 848, 1096, 1140-1141, 1183, 1359-1360, 1447 |
| src/kraft/config\_schemas.py                     |      155 |        7 |     95% |   344-350 |
| src/kraft/console/\_\_init\_\_.py                |        0 |        0 |    100% |           |
| src/kraft/console/acts.py                        |       92 |        1 |     99% |        38 |
| src/kraft/console/app.py                         |      483 |        4 |     99% |348-349, 410, 690 |
| src/kraft/console/chain.py                       |      205 |        3 |     99% |221, 234-235 |
| src/kraft/console/dialogs.py                     |      212 |        2 |     99% |  230, 369 |
| src/kraft/console/live.py                        |      105 |        1 |     99% |       114 |
| src/kraft/console/moments.py                     |       78 |        0 |    100% |           |
| src/kraft/console/output.py                      |       53 |        0 |    100% |           |
| src/kraft/console/panels.py                      |       97 |        4 |     96% |59, 157-159 |
| src/kraft/console/prompt.py                      |      140 |        4 |     97% |56, 130, 149, 192 |
| src/kraft/console/pulse.py                       |      128 |        0 |    100% |           |
| src/kraft/console/runner.py                      |      113 |        0 |    100% |           |
| src/kraft/console/screens/\_\_init\_\_.py        |       19 |        1 |     95% |        28 |
| src/kraft/console/screens/addons.py              |      245 |        5 |     98% |309-312, 317, 406 |
| src/kraft/console/screens/board.py               |      405 |        9 |     98% |397, 400, 411, 540, 576-580 |
| src/kraft/console/screens/item.py                |      495 |       10 |     98% |470, 482-483, 506, 555, 647-648, 674, 733-734 |
| src/kraft/console/screens/item\_chain.py         |      138 |        4 |     97% |68-69, 172, 192 |
| src/kraft/console/screens/item\_menu.py          |      116 |        5 |     96% |136, 144-147 |
| src/kraft/console/screens/new\_item.py           |      103 |        4 |     96% |143-145, 178 |
| src/kraft/console/screens/repos.py               |       86 |        2 |     98% |   105-106 |
| src/kraft/console/screens/server.py              |      235 |        9 |     96% |303, 335, 362-364, 373, 376-378 |
| src/kraft/console/signin.py                      |       21 |        2 |     90% |    17, 21 |
| src/kraft/console/status.py                      |       91 |        0 |    100% |           |
| src/kraft/console/tail.py                        |       49 |        1 |     98% |        68 |
| src/kraft/console/theme.py                       |        3 |        0 |    100% |           |
| src/kraft/console/words.py                       |      468 |        5 |     99% |113, 430, 468, 601, 629 |
| src/kraft/control\_frames.py                     |       37 |        0 |    100% |           |
| src/kraft/db.py                                  |      151 |        4 |     97% |1813, 1839-1841 |
| src/kraft/delivery.py                            |      107 |        6 |     94% |84, 109-110, 215, 235, 277 |
| src/kraft/detect.py                              |     1085 |       63 |     94% |202, 357-359, 366-368, 455-462, 483, 578-579, 593, 601, 615, 635, 680, 686, 900, 913, 931, 949, 951, 1012-1013, 1087-1088, 1102, 1178, 1181, 1260, 1272, 1285, 1314-1316, 1326, 1467-1468, 1579, 1669-1670, 1672, 1845-1863, 1950 |
| src/kraft/doctor.py                              |      932 |       46 |     95% |118-119, 214, 378-379, 459-460, 524, 528, 601, 605, 651-652, 670-671, 759-760, 806-813, 900, 948-949, 1218-1219, 1272, 1284-1285, 1441-1442, 1513-1514, 1608, 1653, 1663, 1708-1709, 1749-1750, 1765, 1861-1862, 1890, 1894-1895, 1921-1922 |
| src/kraft/drafts/\_\_init\_\_.py                 |        0 |        0 |    100% |           |
| src/kraft/drafts/areas.py                        |        6 |        0 |    100% |           |
| src/kraft/drafts/authored.py                     |      258 |       14 |     95% |102, 154, 178, 336, 349, 354, 362, 375-376, 396, 401, 407, 425, 430 |
| src/kraft/drafts/config.py                       |      114 |        9 |     92% |47, 102-103, 121-122, 173-174, 176-177 |
| src/kraft/drafts/extending.py                    |      402 |       15 |     96% |137, 160, 240, 252, 285, 290, 316, 361, 377, 386, 418, 422, 437, 481, 623 |
| src/kraft/drafts/harnesses.py                    |      335 |       19 |     94% |150, 168, 179, 255, 258, 260, 271, 273, 281, 285-288, 291, 295, 363, 374, 458-460 |
| src/kraft/drafts/intake.py                       |      131 |        5 |     96% |60, 125-126, 196, 204 |
| src/kraft/drafts/item.py                         |       89 |        2 |     98% |   88, 118 |
| src/kraft/drafts/ops.py                          |      852 |       72 |     92% |96, 189-190, 211, 220, 222, 227, 233, 239, 245-246, 252-253, 269, 274, 368, 375-376, 432, 469, 471, 473, 513, 552-553, 583, 614, 634, 656, 661-662, 667, 677, 714, 761, 777-782, 794, 819, 852, 860, 866, 888, 914, 943, 947, 950, 977, 1029, 1054, 1072, 1098, 1115, 1117, 1121-1123, 1126, 1129, 1144, 1147, 1174, 1180-1181, 1191, 1193, 1306-1307 |
| src/kraft/drafts/policy.py                       |      178 |       12 |     93% |65, 79, 96-98, 113, 181, 194-195, 255, 257, 260 |
| src/kraft/drafts/policy\_caps.py                 |       60 |        3 |     95% | 43, 49-50 |
| src/kraft/drafts/preserve.py                     |      337 |       19 |     94% |117, 137, 140, 230-231, 266-267, 270, 420-427, 432, 449, 553, 601 |
| src/kraft/drafts/repos.py                        |      164 |        8 |     95% |38, 46, 51, 79, 184, 227, 232-233 |
| src/kraft/drafts/resolve.py                      |      542 |       26 |     95% |125, 132-133, 189-190, 219, 225-226, 297-298, 393-394, 409-410, 449, 467, 655, 672, 680, 835, 843-844, 859, 891, 923-924 |
| src/kraft/drafts/store.py                        |       78 |        0 |    100% |           |
| src/kraft/escalate.py                            |      441 |       12 |     97% |227, 340, 442, 444, 446, 467, 705, 966, 1054, 1295, 1304-1305 |
| src/kraft/events.py                              |       40 |        0 |    100% |           |
| src/kraft/executor/\_\_init\_\_.py               |       10 |        0 |    100% |           |
| src/kraft/executor/context.py                    |       78 |        2 |     97% |  329, 363 |
| src/kraft/executor/dispatch.py                   |     1329 |       36 |     97% |153-154, 354, 413, 442, 460, 471, 506, 605, 641-642, 792, 1540-1542, 1596-1597, 1861-1863, 2188-2189, 2201-2203, 2275, 2310-2313, 2800, 2810, 3674, 3734, 4147, 4153 |
| src/kraft/executor/entry.py                      |      220 |        1 |     99% |       527 |
| src/kraft/executor/fallback.py                   |       87 |        0 |    100% |           |
| src/kraft/executor/gates.py                      |      547 |       13 |     98% |449, 666, 669, 672, 677, 769, 1201, 1215, 1232, 1347-1348, 1471, 1793 |
| src/kraft/executor/join.py                       |      368 |       32 |     91% |97, 104, 142-143, 152, 162, 197, 209, 316, 318, 321-324, 430-432, 435-437, 452-459, 490, 496, 526-528, 623-626, 708-709 |
| src/kraft/executor/prompts.py                    |      229 |        7 |     97% |247-254, 373, 732 |
| src/kraft/executor/read\_only.py                 |       87 |        4 |     95% |67-68, 93, 114 |
| src/kraft/executor/replies.py                    |      710 |       42 |     94% |158, 179, 280, 285-287, 400-401, 409-410, 611, 659-660, 663-664, 674, 684, 835, 853, 857, 915-916, 933-935, 937, 974, 999-1001, 1051, 1057-1059, 1104-1105, 1114, 1212, 1271, 1273, 1321, 1328, 1333 |
| src/kraft/executor/reply\_round.py               |       72 |        1 |     99% |       151 |
| src/kraft/executor/resuming.py                   |       98 |        2 |     98% |  169, 212 |
| src/kraft/executor/retry.py                      |       29 |        0 |    100% |           |
| src/kraft/executor/round\_prompts.py             |      191 |        5 |     97% |369, 406, 427-428, 467 |
| src/kraft/executor/slices.py                     |      225 |       20 |     91% |82, 96, 126, 131, 188, 296-297, 361-363, 373-375, 433-434, 454, 478-480, 489, 491 |
| src/kraft/executor/stops.py                      |      199 |        1 |     99% |       164 |
| src/kraft/executor/walk.py                       |     1446 |       43 |     97% |117-118, 920, 1021, 1092-1093, 1239, 1362, 1366, 1438-1441, 1448-1449, 1483, 1488-1489, 1599, 1612, 1658, 1841-1842, 1896-1897, 1900, 2015-2020, 2464, 2510, 2534, 2651, 2716, 2966-2967, 3129, 3381, 3718, 3975, 4069, 4476 |
| src/kraft/findings.py                            |      135 |        0 |    100% |           |
| src/kraft/forges.py                              |      224 |        6 |     97% |30-31, 56-57, 221-222 |
| src/kraft/gate\_review.py                        |      186 |        6 |     97% |179-180, 214-217, 322, 561 |
| src/kraft/grants.py                              |       64 |        0 |    100% |           |
| src/kraft/harness.py                             |      495 |       19 |     96% |261, 286, 307, 327, 334, 341, 353, 512, 751, 753, 755, 764, 793-794, 835, 921-923, 1056 |
| src/kraft/identity.py                            |       45 |        0 |    100% |           |
| src/kraft/ids.py                                 |       29 |        0 |    100% |           |
| src/kraft/index/\_\_init\_\_.py                  |        0 |        0 |    100% |           |
| src/kraft/index/chunk.py                         |       44 |        1 |     98% |        65 |
| src/kraft/index/db.py                            |       68 |        5 |     93% |158-159, 168-170 |
| src/kraft/index/embed.py                         |       75 |        9 |     88% |42-43, 80, 100-102, 122-124 |
| src/kraft/index/ingest.py                        |      282 |        9 |     97% |242-243, 397, 487-489, 599-601 |
| src/kraft/index/service.py                       |      470 |       31 |     93% |141-143, 159, 164, 219, 291-293, 330, 349-351, 404-405, 410, 413-414, 642, 693-694, 710, 728, 732-733, 928, 931, 937, 960, 963, 1021 |
| src/kraft/init.py                                |      150 |       10 |     93% |48-50, 155-156, 188-191, 229-230 |
| src/kraft/inplace/\_\_init\_\_.py                |       44 |        0 |    100% |           |
| src/kraft/inplace/base.py                        |      127 |        5 |     96% |96-98, 252, 267 |
| src/kraft/inplace/copy.py                        |       74 |        0 |    100% |           |
| src/kraft/inplace/rebasing.py                    |      122 |        9 |     93% |71, 103, 110-111, 118, 138-139, 239-240 |
| src/kraft/inplace/taking.py                      |      146 |        4 |     97% |43, 50, 64, 221 |
| src/kraft/inplace/task\_check.py                 |      207 |        3 |     99% |188, 354-355 |
| src/kraft/intake.py                              |      144 |       13 |     91% |58, 102-104, 120, 163-164, 202-204, 245-250, 287 |
| src/kraft/intent.py                              |      198 |        9 |     95% |91-92, 186, 203, 264-265, 321-322, 339 |
| src/kraft/item\_paths.py                         |      355 |       67 |     81% |160, 273-274, 283-286, 288-289, 479, 507, 536-537, 551-554, 566-582, 592-596, 599-601, 618-633, 640-641, 655, 669-672, 756-757, 779 |
| src/kraft/item\_rules.py                         |      116 |        1 |     99% |       216 |
| src/kraft/logs.py                                |      348 |       17 |     95% |108, 129, 138, 146, 151-154, 185, 190, 359, 376, 392-393, 401-402, 528 |
| src/kraft/mcp.py                                 |      299 |        6 |     98% |76, 161, 165-166, 1068-1070 |
| src/kraft/mr\_poller.py                          |       68 |        9 |     87% |78-79, 91-92, 98, 133-136 |
| src/kraft/node\_runs.py                          |      104 |        5 |     95% |51, 116-117, 154-155 |
| src/kraft/notify.py                              |      236 |       20 |     92% |202-203, 235-238, 255-257, 337-344, 357-360, 434-437, 466 |
| src/kraft/open\_agents.py                        |      210 |       19 |     91% |68, 82, 110, 114-115, 148, 251, 258-259, 285, 298-299, 306-311, 350, 360 |
| src/kraft/outputs.py                             |      265 |       25 |     91% |125, 145-146, 149, 153-154, 158-164, 216-217, 225-226, 297-300, 344, 366, 368, 416-417 |
| src/kraft/overrides.py                           |      127 |        6 |     95% |140, 144, 224-225, 231-232 |
| src/kraft/paths.py                               |      108 |        0 |    100% |           |
| src/kraft/permission\_hooks.py                   |       70 |        1 |     99% |        40 |
| src/kraft/permission\_rules.py                   |       40 |        0 |    100% |           |
| src/kraft/pidfile.py                             |      126 |       19 |     85% |51-52, 57-58, 80-81, 119, 136, 147-148, 162-163, 171-172, 174, 198-199, 201-202 |
| src/kraft/plugin\_home.py                        |      129 |       10 |     92% |101-102, 115-118, 176-181 |
| src/kraft/policy.py                              |      873 |       25 |     97% |193, 225, 350-351, 680, 685-686, 1415, 1619, 1873-1882, 1962, 1969, 1983, 1987-1991, 1996 |
| src/kraft/proc\_identity.py                      |       52 |        6 |     88% |24-25, 33-34, 111-112 |
| src/kraft/progress.py                            |      195 |        1 |     99% |       389 |
| src/kraft/rate\_limit\_retry.py                  |       73 |        8 |     89% |56, 171-173, 194-197 |
| src/kraft/redact.py                              |       48 |        2 |     96% |     53-54 |
| src/kraft/registration.py                        |      126 |        0 |    100% |           |
| src/kraft/remote/\_\_init\_\_.py                 |        0 |        0 |    100% |           |
| src/kraft/remote/blobs.py                        |       56 |        0 |    100% |           |
| src/kraft/remote/bundle.py                       |       67 |        7 |     90% |58, 83, 94-95, 116, 131-132 |
| src/kraft/remote/channels.py                     |       65 |       13 |     80% |62-63, 68-71, 74-75, 93-97 |
| src/kraft/remote/check.py                        |       92 |        9 |     90% |96, 134-135, 145-146, 149-150, 154, 157 |
| src/kraft/remote/control.py                      |      132 |        4 |     97% |79-80, 112-113 |
| src/kraft/remote/daemon.py                       |      151 |        6 |     96% |46-47, 82, 201-202, 204 |
| src/kraft/remote/files.py                        |      143 |        4 |     97% |56, 118, 169-170 |
| src/kraft/remote/forwarder.py                    |       41 |        2 |     95% |     61-62 |
| src/kraft/remote/hub.py                          |      345 |       12 |     97% |207-209, 212-213, 289, 324, 399, 421, 428, 568-569 |
| src/kraft/remote/jobs.py                         |      292 |       14 |     95% |180-181, 217-220, 302, 326-327, 379-380, 408-410 |
| src/kraft/remote/launch.py                       |      220 |       15 |     93% |100-101, 147-158, 175-176, 217-218, 246, 249-251, 306, 333, 467 |
| src/kraft/remote/lfs.py                          |      141 |        4 |     97% |119, 212-213, 251 |
| src/kraft/remote/listener.py                     |       76 |        0 |    100% |           |
| src/kraft/remote/local\_jobs.py                  |      173 |       17 |     90% |53, 82, 86, 166-167, 181-182, 187-188, 204-206, 232-235, 251 |
| src/kraft/remote/local\_link.py                  |      365 |        7 |     98% |143, 413-415, 441, 451, 521 |
| src/kraft/remote/local\_serve.py                 |      164 |        8 |     95% |46-47, 78-79, 104-105, 167, 211 |
| src/kraft/remote/machine.py                      |      435 |       43 |     90% |52, 127-130, 144-153, 250, 281-283, 308, 475, 496-504, 507-508, 520-522, 565-566, 674, 680-685, 698-700, 707-712, 733 |
| src/kraft/remote/machine\_config.py              |       23 |        0 |    100% |           |
| src/kraft/remote/paths.py                        |       19 |        0 |    100% |           |
| src/kraft/remote/placement.py                    |       85 |        1 |     99% |       120 |
| src/kraft/remote/protocol.py                     |      120 |        4 |     97% |211, 270-271, 279 |
| src/kraft/remote/registry.py                     |      155 |        0 |    100% |           |
| src/kraft/remote/respawn.py                      |       16 |        0 |    100% |           |
| src/kraft/remote/runs.py                         |      393 |       16 |     96% |103-104, 288-289, 327, 376, 470-471, 512, 527-528, 564-565, 567, 592-593 |
| src/kraft/remote/sandboxed.py                    |      146 |       19 |     87% |94, 99, 115-116, 235, 252-254, 271, 284-289, 296, 338-343 |
| src/kraft/remote/sockets.py                      |       27 |        2 |     93% |    31, 33 |
| src/kraft/remote/standin.py                      |       72 |       55 |     24% |44-45, 57-125 |
| src/kraft/remote/transport.py                    |       57 |        5 |     91% |36-37, 45, 72-73 |
| src/kraft/remote/workdir.py                      |       86 |        0 |    100% |           |
| src/kraft/render.py                              |      324 |       26 |     92% |76-77, 133, 140, 424, 435, 463-464, 493, 506, 512-516, 567-574, 650, 662, 688 |
| src/kraft/review.py                              |      183 |        5 |     97% |99, 227, 231, 279, 332 |
| src/kraft/review\_reply.py                       |      100 |        7 |     93% |105-106, 138-139, 144, 168, 231 |
| src/kraft/reviewed\_head.py                      |      133 |        3 |     98% |298-299, 301 |
| src/kraft/role\_asks.py                          |      681 |       40 |     94% |89, 101, 153, 166, 296, 308, 373, 376, 432, 471, 473, 479, 498, 502, 505, 518, 535, 576, 594, 607-608, 638, 733-734, 740, 787, 801-804, 877, 892, 918-919, 1036, 1054, 1129, 1141, 1146, 1154 |
| src/kraft/skill.py                               |       88 |        8 |     91% |83-84, 113, 199, 204-205, 209-210 |
| src/kraft/slices.py                              |      122 |        0 |    100% |           |
| src/kraft/slices\_docs.py                        |       19 |        0 |    100% |           |
| src/kraft/start\_check.py                        |       39 |        6 |     85% |40-42, 49-50, 58 |
| src/kraft/start\_queue.py                        |      148 |        6 |     96% |107, 152, 301-304 |
| src/kraft/storage.py                             |      304 |       18 |     94% |110-111, 140-141, 176-177, 193-194, 214, 264-271, 416, 551-554 |
| src/kraft/store/\_\_init\_\_.py                  |       19 |        0 |    100% |           |
| src/kraft/store/\_common.py                      |       56 |        2 |     96% |  140, 158 |
| src/kraft/store/agents.py                        |       66 |        0 |    100% |           |
| src/kraft/store/asks.py                          |      100 |        2 |     98% |  256, 287 |
| src/kraft/store/budget.py                        |       87 |        3 |     97% |   147-153 |
| src/kraft/store/chain.py                         |      315 |        6 |     98% |337, 341, 700, 796-798 |
| src/kraft/store/chat.py                          |       91 |        1 |     99% |       198 |
| src/kraft/store/counters.py                      |       59 |        0 |    100% |           |
| src/kraft/store/forge\_pins.py                   |       10 |        0 |    100% |           |
| src/kraft/store/forks.py                         |       43 |        0 |    100% |           |
| src/kraft/store/gates.py                         |      263 |        1 |     99% |       473 |
| src/kraft/store/intake.py                        |       14 |        0 |    100% |           |
| src/kraft/store/passes.py                        |       63 |        0 |    100% |           |
| src/kraft/store/repos.py                         |       19 |        0 |    100% |           |
| src/kraft/store/review.py                        |      190 |        4 |     98% |213, 218, 225-226 |
| src/kraft/store/roles.py                         |      204 |        4 |     98% |100, 324, 411, 455 |
| src/kraft/store/sessions.py                      |      236 |        0 |    100% |           |
| src/kraft/store/slices.py                        |      132 |        7 |     95% |126-127, 143-144, 242, 301, 319 |
| src/kraft/store/work\_items.py                   |      452 |        6 |     99% |160, 448, 494, 623, 823, 830 |
| src/kraft/subagents.py                           |      132 |        3 |     98% | 30, 34-35 |
| src/kraft/supervisor.py                          |      342 |       19 |     94% |212, 237, 248, 253-254, 265-266, 321-322, 384-385, 392-393, 412-416, 441, 453, 552 |
| src/kraft/takeover.py                            |      324 |       17 |     95% |115, 193, 205, 256-259, 269, 300, 332, 364-365, 431, 487, 512, 517, 539 |
| src/kraft/takeover\_gate.py                      |      110 |        1 |     99% |        90 |
| src/kraft/takeover\_lookup.py                    |       72 |        5 |     93% |48, 64, 72, 75-76 |
| src/kraft/templates/\_\_init\_\_.py              |        0 |        0 |    100% |           |
| src/kraft/templates/catalogue.py                 |       86 |        0 |    100% |           |
| src/kraft/templates/environment.py               |      391 |        6 |     98% |615, 617, 683-684, 708-709 |
| src/kraft/templates/extension.py                 |      216 |        9 |     96% |68-69, 133, 210, 230, 236, 248, 291-292 |
| src/kraft/templates/forks.py                     |      108 |        0 |    100% |           |
| src/kraft/templates/library.py                   |      979 |       25 |     97% |161, 292-293, 341, 361, 550-551, 570, 592-593, 606-607, 657, 666-667, 805, 1275, 1303, 1379-1380, 1583, 1608-1610, 1680, 1805 |
| src/kraft/templates/models.py                    |     1224 |       14 |     99% |130, 133, 889-890, 971, 1077, 1285, 1608, 2049, 2341-2342, 2594, 2648, 2877 |
| src/kraft/templates/one\_off.py                  |       85 |        4 |     95% |79, 101, 122, 145 |
| src/kraft/templates/positions.py                 |       57 |        0 |    100% |           |
| src/kraft/templates/retry.py                     |      116 |       11 |     91% |149-150, 206-207, 211, 221-223, 226-227, 234 |
| src/kraft/templates/revision.py                  |      344 |       22 |     94% |252, 299, 305, 310-312, 366, 431-432, 441-443, 512-516, 566, 656, 669, 718-719, 721, 735 |
| src/kraft/templates/slicing.py                   |      143 |       12 |     92% |122, 136, 143, 148, 171-172, 183, 235, 238, 241, 268, 306 |
| src/kraft/timeline.py                            |      482 |        2 |     99% |  447, 617 |
| src/kraft/timeline\_chain.py                     |      117 |        0 |    100% |           |
| src/kraft/timeline\_read.py                      |       23 |        0 |    100% |           |
| src/kraft/triggers.py                            |       79 |        6 |     92% |107-108, 148-151 |
| src/kraft/update.py                              |      332 |       18 |     95% |125-129, 134, 219-220, 249-252, 371-372, 374, 475-476, 583, 603, 615 |
| src/kraft/usage.py                               |      691 |       30 |     96% |120-121, 227, 366, 487, 547, 571-572, 587-588, 594-595, 647, 728, 752-753, 1073-1074, 1179-1180, 1213-1214, 1352-1353, 1388-1389, 1407-1408, 1647, 1659 |
| src/kraft/vocab/\_\_init\_\_.py                  |        8 |        0 |    100% |           |
| src/kraft/vocab/display.py                       |       21 |        0 |    100% |           |
| src/kraft/vocab/events/\_\_init\_\_.py           |       34 |        0 |    100% |           |
| src/kraft/vocab/events/agent.py                  |       13 |        0 |    100% |           |
| src/kraft/vocab/events/chain.py                  |       37 |        0 |    100% |           |
| src/kraft/vocab/events/escalation.py             |       19 |        0 |    100% |           |
| src/kraft/vocab/events/forge.py                  |       42 |        0 |    100% |           |
| src/kraft/vocab/events/gate.py                   |       27 |        0 |    100% |           |
| src/kraft/vocab/events/limit.py                  |       17 |        0 |    100% |           |
| src/kraft/vocab/events/remote.py                 |       13 |        0 |    100% |           |
| src/kraft/vocab/events/sandbox.py                |       14 |        0 |    100% |           |
| src/kraft/vocab/events/session.py                |       17 |        0 |    100% |           |
| src/kraft/vocab/events/settings.py               |       15 |        0 |    100% |           |
| src/kraft/vocab/events/traits.py                 |        8 |        0 |    100% |           |
| src/kraft/vocab/events/work\_item.py             |       45 |        0 |    100% |           |
| src/kraft/vocab/review.py                        |       22 |        0 |    100% |           |
| src/kraft/vocab/session.py                       |       43 |        0 |    100% |           |
| src/kraft/vocab/sql.py                           |       29 |        0 |    100% |           |
| src/kraft/vocab/stop.py                          |       29 |        0 |    100% |           |
| src/kraft/vocab/total.py                         |       11 |        0 |    100% |           |
| src/kraft/vocab/work\_item.py                    |      107 |        0 |    100% |           |
| src/kraft/waits.py                               |      164 |        8 |     95% |422, 497-499, 509-512 |
| src/kraft/when\_free.py                          |      431 |       30 |     93% |77, 156-158, 197-199, 248, 394, 396, 442-444, 586-588, 602, 617-623, 631-644, 652, 814 |
| src/kraft/worker/\_\_init\_\_.py                 |        0 |        0 |    100% |           |
| src/kraft/worker/backends/\_\_init\_\_.py        |       48 |        0 |    100% |           |
| src/kraft/worker/backends/bwrap.py               |      332 |       25 |     92% |173, 216, 261-264, 279-280, 296, 318, 331, 383, 386, 390, 407, 421, 447, 532-533, 537, 621, 648, 651-653 |
| src/kraft/worker/backends/docker.py              |      770 |       54 |     93% |340-343, 355-362, 439, 554, 602, 611-612, 630, 660, 685-686, 713, 716-719, 821, 1037-1038, 1151-1152, 1179, 1239, 1335-1338, 1431-1432, 1457-1458, 1501, 1565-1566, 1610, 1639, 1721-1722, 1730-1731, 1771-1772, 1871-1872, 1896-1897 |
| src/kraft/worker/backends/docker\_forward.py     |      136 |        7 |     95% |92-93, 95, 214-216, 224 |
| src/kraft/worker/backends/seatbelt.py            |      150 |        3 |     98% |   367-369 |
| src/kraft/worker/ca.py                           |      108 |        1 |     99% |       306 |
| src/kraft/worker/callback.py                     |       37 |        1 |     97% |        43 |
| src/kraft/worker/channel.py                      |      174 |        7 |     96% |179, 187, 221-222, 323, 349-350 |
| src/kraft/worker/egress.py                       |      518 |       36 |     93% |292-293, 299, 340-342, 361, 398, 404, 420-421, 431, 449, 451, 511, 572, 580-581, 716, 734, 792, 808, 841-842, 844-845, 857, 860, 890-891, 941-946 |
| src/kraft/worker/env.py                          |       11 |        0 |    100% |           |
| src/kraft/worker/host\_view.py                   |      206 |       11 |     95% |164, 166-167, 173, 186, 212-213, 218, 222, 337, 349 |
| src/kraft/worker/inject.py                       |      238 |       18 |     92% |194, 214, 230, 241, 253, 351, 365, 374, 384, 390, 393, 407, 410, 415, 424-427 |
| src/kraft/worker/kit.py                          |      421 |       10 |     98% |124, 238-240, 430, 669-670, 672, 698, 732 |
| src/kraft/worker/mounts.py                       |      102 |        2 |     98% |   230-231 |
| src/kraft/worker/os\_init.py                     |      424 |      211 |     50% |77, 87, 91-102, 111-196, 203-218, 237, 245-263, 284, 286-292, 296-297, 310-311, 331-332, 363-364, 384, 390-392, 404, 432, 487-491, 515-516, 521-584, 588-592, 596 |
| src/kraft/worker/os\_seccomp.py                  |       34 |        0 |    100% |           |
| src/kraft/worker/reattach.py                     |      454 |       29 |     94% |135-136, 219-220, 357, 412, 424-425, 457, 530, 559-560, 568, 584-585, 666, 866-867, 893-897, 928, 986-990, 1003-1004, 1048-1049 |
| src/kraft/worker/refstore.py                     |      325 |        9 |     97% |210, 213, 222, 426-427, 589-590, 620, 643 |
| src/kraft/worker/sandbox.py                      |      169 |        5 |     97% |134, 178-179, 216, 241 |
| src/kraft/worker/session\_mcp.py                 |       23 |        4 |     83% |45, 50-51, 53 |
| src/kraft/worker/shim.py                         |       10 |        0 |    100% |           |
| src/kraft/worker/steering.py                     |       37 |        0 |    100% |           |
| src/kraft/worker/tree\_walk.py                   |       99 |       12 |     88% |71-72, 132-133, 135-136, 171-172, 181-182, 185-186 |
| src/kraft/worker/worktree\_read.py               |       90 |        8 |     91% |52, 165-167, 170-174, 182-183 |
| src/kraft/ws.py                                  |       86 |        4 |     95% |97, 100-102 |
| src/kraft/yamlload.py                            |       11 |        0 |    100% |           |
| **TOTAL**                                        | **76476** | **3904** | **95%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/itsOmidKarami/kraft/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/itsOmidKarami/kraft/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/itsOmidKarami/kraft/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/itsOmidKarami/kraft/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2FitsOmidKarami%2Fkraft%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/itsOmidKarami/kraft/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.