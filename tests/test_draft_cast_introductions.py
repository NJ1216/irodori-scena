from __future__ import annotations

import scena_test_isolation  # noqa: F401
import unittest

from server.app import draft_reader_introduction
from server.modules.draft_jobs import _script_cast_contexts
from server.modules.draft_plan_contracts import plan_from_records
from server.modules.project_repository import repair_draft_cast_context_placeholders


class DraftCastIntroductionTests(unittest.TestCase):
    def test_narrative_plan_description_is_preserved(self) -> None:
        contexts = _script_cast_contexts(
            {"cast_contexts": {"A": {"role": "書店主", "description": "雨の日だけ店を開く、少し皮肉屋の書店主。"}}},
            [{"cast": "A", "reader_facing_introduction_seed": "紗良は書店主として登場する人物。"}],
            {"cast-a": "A"},
        )
        self.assertEqual(contexts["cast-a"]["description"], "雨の日だけ店を開く、少し皮肉屋の書店主。")

    def test_database_style_plan_description_uses_narrative_fallback(self) -> None:
        contexts = _script_cast_contexts(
            {"cast_contexts": {"A": {"role": "書店主", "description": "名前：佐倉 紗良　読み：さくら さら　年齢：24歳"}}},
            [{"cast": "A", "reader_facing_introduction_seed": "紗良は、書店主を務める少し皮肉屋な人物。"}],
            {"cast-a": "A"},
        )
        self.assertEqual(contexts["cast-a"]["description"], "紗良は、書店主を務める少し皮肉屋な人物。")

    def test_recorded_shifted_cast_record_moves_the_introduction_out_of_the_role(self) -> None:
        # ai_job_1e0602ce5e9e (gemma 26B, ordered plan): each record put 「名前：紹介」 in role and only the name in text,
        # so the cast list showed the introduction in the bold role style and the bare name as the introduction.
        recorded = (
            {"kind": "cast", "alias": "A", "text": "ことは",
             "role": "ことは：封印から目覚め、現代の静寂の中で悠希との絆を慈しむ巫女。世俗離れした優雅さと芯の強さを持つ。"},
            {"kind": "cast", "alias": "B", "text": "御上悠希",
             "role": "御上悠希：考古科学者として未知の解明に奔走しながら、ことはの精神的な支えとなる理知的な女性。"},
        )
        contexts = _script_cast_contexts(
            plan_from_records(recorded),
            [
                {"cast": "A", "name": "ことは", "reader_facing_role_seed": "封印の巫女", "reader_facing_introduction_seed": "seed A"},
                {"cast": "B", "name": "御上悠希", "reader_facing_role_seed": "考古科学者", "reader_facing_introduction_seed": "seed B"},
            ],
            {"cast-a": "A", "cast-b": "B"},
        )
        self.assertEqual(contexts["cast-a"], {
            "role": "封印の巫女",
            "description": "封印から目覚め、現代の静寂の中で悠希との絆を慈しむ巫女。世俗離れした優雅さと芯の強さを持つ。",
        })
        self.assertEqual(contexts["cast-b"], {
            "role": "考古科学者",
            "description": "考古科学者として未知の解明に奔走しながら、ことはの精神的な支えとなる理知的な女性。",
        })

    def test_shifted_record_without_name_label_and_sibling_kept(self) -> None:
        contexts = _script_cast_contexts(
            {"cast_contexts": {
                "A": {"role": "穏やかで芯の強い巫女。悠希を深く信頼している。", "description": "ことは"},
                "B": {"role": "考古科学者", "description": "御上悠希"},
                "C": {"role": "常連客", "description": "店主を気遣う穏やかな常連客。"},
            }},
            [
                {"cast": "A", "name": "ことは", "reader_facing_introduction_seed": "seed A"},
                {"cast": "B", "name": "御上悠希", "reader_facing_introduction_seed": "seed B"},
                {"cast": "C", "name": "蓮", "reader_facing_introduction_seed": "seed C"},
            ],
            {"cast-a": "A", "cast-b": "B", "cast-c": "C"},
        )
        self.assertEqual(contexts["cast-a"], {"role": "登場人物", "description": "穏やかで芯の強い巫女。悠希を深く信頼している。"})
        # A short role beside a bare name stays the role; the name alone is no introduction, so the seed is used.
        self.assertEqual(contexts["cast-b"], {"role": "考古科学者", "description": "seed B"})
        self.assertEqual(contexts["cast-c"], {"role": "常連客", "description": "店主を気遣う穏やかな常連客。"})

    def test_name_with_full_stop_does_not_make_a_short_role_a_sentence(self) -> None:
        contexts = _script_cast_contexts(
            {"cast_contexts": {
                "A": {"role": "モーニング娘。のセンター", "description": "モーニング娘。"},
                "B": {"role": "モーニング娘。：明るく元気なアイドル。", "description": "モーニング娘。"},
            }},
            [
                {"cast": "A", "name": "モーニング娘。", "reader_facing_introduction_seed": "seed A"},
                {"cast": "B", "name": "モーニング娘。", "reader_facing_introduction_seed": "seed B"},
            ],
            {"cast-a": "A", "cast-b": "B"},
        )
        self.assertEqual(contexts["cast-a"], {"role": "モーニング娘。のセンター", "description": "seed A"})
        self.assertEqual(contexts["cast-b"], {"role": "登場人物", "description": "明るく元気なアイドル。"})

    def test_fallback_does_not_import_unselected_optional_background(self) -> None:
        introduction = draft_reader_introduction({
            "name": "佐倉 紗良",
            "profileDetails": {"role": "古書店の店主", "personality": "少し皮肉屋", "background": "本好きの客には親切に接する。"},
        })
        self.assertEqual(introduction, "佐倉 紗良は、古書店の店主を務める少し皮肉屋な人物。")
        self.assertNotIn("名前：", introduction)
        self.assertNotIn("読み：", introduction)

    def test_missing_plan_record_keeps_each_cast_role_and_introduction(self) -> None:
        contexts = _script_cast_contexts(
            {"cast_contexts": {}},
            [
                {
                    "cast": "A",
                    "reader_facing_role_seed": "古書店主",
                    "reader_facing_introduction_seed": "紗良は、古書店主を務める少し皮肉屋な人物。",
                },
                {
                    "cast": "B",
                    "reader_facing_role_seed": "常連客",
                    "reader_facing_introduction_seed": "蓮は、店主を気遣う穏やかな常連客。",
                },
            ],
            {"cast-a": "A", "cast-b": "B"},
        )
        self.assertEqual(contexts["cast-a"], {
            "role": "古書店主",
            "description": "紗良は、古書店主を務める少し皮肉屋な人物。",
        })
        self.assertEqual(contexts["cast-b"], {
            "role": "常連客",
            "description": "蓮は、店主を気遣う穏やかな常連客。",
        })

    def test_saved_regression_placeholder_is_repaired_without_touching_user_copy(self) -> None:
        project = {
            "characters": [
                {
                    "id": "cast-a",
                    "name": "紗良",
                    "profileDetails": {"role": "古書店主", "personality": "少し皮肉屋"},
                },
                {"id": "cast-b", "name": "蓮", "profileDetails": {"role": "常連客"}},
            ],
            "scriptCastContexts": {
                "cast-a": {"role": "登場人物", "description": "この台本の登場人物。"},
                "cast-b": {"role": "登場人物", "description": "ユーザーが編集した紹介。"},
            },
        }
        repair_draft_cast_context_placeholders(project)
        self.assertEqual(project["scriptCastContexts"]["cast-a"], {
            "role": "古書店主",
            "description": "紗良は、古書店主を務める少し皮肉屋な人物。",
        })
        self.assertEqual(project["scriptCastContexts"]["cast-b"], {
            "role": "登場人物",
            "description": "ユーザーが編集した紹介。",
        })


if __name__ == "__main__":
    unittest.main()
