from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.build_audio import AudioBuilder, SAMPLE_RATE, digest, reading, signature


class PlaylistBuilder(AudioBuilder):
    def __init__(self, directory):
        super().__init__(directory, directory / 'cache', directory / 'audio')
        self.silence = self.cache / 'test.pcm'
        self.silence.write_bytes(bytes(SAMPLE_RATE * 2))
        self.segments = {}

    def clip(self, lang, text):
        return self.silence

    def stream_segment(self, segments):
        name = digest(segments)[:24] + '.aac'
        self.segments[name] = segments
        duration = sum(1 if lang else gap / 1000 for lang, _, gap in segments)
        return name, duration

    def playlist(self, name):
        lines = (self.output / 'streams' / name).read_text(encoding='utf-8').splitlines()
        return [self.segments[line] for line in lines if line.endswith('.aac')]


class WordBookAudioTest(unittest.TestCase):
    def test_progressive_example_waits_one_second_after_the_word_translation(self):
        row = {'zh': '你好。', 'ja': 'こんにちは。', 'intro': {'zh': '好', 'ja': 'よい'}}
        self.assertEqual(list(reading([row], bilingual=True)), [
            ('zh', '好', 270, 0), ('ja', 'よい', 1000, 0),
            ('zh', '你好。', 270, 0), ('ja', 'こんにちは。', 1000, 0),
        ])
        different_word = {**row, 'intro': {'zh': '你', 'ja': 'あなた'}}
        self.assertNotEqual(signature([row]), signature([different_word]))

    def test_shuffle_playlist_keeps_each_intro_once_and_repeats_only_the_example(self):
        rows = [
            {'zh': '你好。', 'ja': 'こんにちは。', 'intro': {'zh': '好', 'ja': 'よい'}},
            {'zh': '明天见。', 'ja': 'また明日。', 'intro': {'zh': '明天', 'ja': '明日'}},
        ]
        with TemporaryDirectory() as directory:
            builder = PlaylistBuilder(Path(directory))
            stream = builder.stream(rows, bilingual=True, singles=True, shuffle=True)
            self.assertEqual(sorted(item['order'] for item in stream['shuffles']), [[0, 1], [1, 0]])
            shuffled = next(item for item in stream['shuffles'] if item['order'] == [1, 0])
            playlist = builder.playlist(shuffled['prefix'] + '-2-2000.m3u8')
            self.assertEqual([segment[0] for segment in playlist], [
                ('zh', '明天', 0), ('', '', 1000),
                ('zh', '明天见。', 0), ('', '', 2000), ('zh', '明天见。', 0), ('', '', 2000),
                ('zh', '好', 0), ('', '', 1000),
                ('zh', '你好。', 0), ('', '', 2000), ('zh', '你好。', 0),
            ])
            self.assertEqual([part[2] for part in playlist[0] if part[0] == ''], [270])
            self.assertIn(('ja', '明日', 0), playlist[0])
            self.assertIn(('ja', 'また明日。', 0), playlist[2])
            single = stream['items'][signature([rows[0]])]
            self.assertEqual([segment[0] for segment in builder.playlist(single[0])],
                             [('zh', '好', 0), ('', '', 1000), ('zh', '你好。', 0)])
            self.assertAlmostEqual(stream['intros'][0][1], 1.27)
            self.assertAlmostEqual(stream['introGap'], 1.0)
