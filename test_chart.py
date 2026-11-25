import unittest

from chart import birth_chart


class ChartBoundaryTests(unittest.TestCase):
    def test_leap_month(self):
        lunar = birth_chart(2023, 2, 1, 9, 0, "女", "农历", leap=True)
        solar = birth_chart(2023, 3, 22, 9, 0, "女", "公历")
        self.assertEqual(lunar, solar)

    def test_spring_transition(self):
        for minute, year, month in [(26, "癸卯", "乙丑"), (28, "甲辰", "丙寅")]:
            with self.subTest(minute=minute):
                pillars = birth_chart(2024, 2, 4, 16, minute, "男", "公历")["四柱"]
                self.assertEqual((pillars["年柱"], pillars["月柱"]), (year, month))

    def test_late_zi_hour(self):
        pillars = birth_chart(2023, 2, 24, 23, 0, "女", "公历")["四柱"]
        self.assertEqual((pillars["日柱"], pillars["时柱"]), ("癸丑", "甲子"))
