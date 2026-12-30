MANIA = 3


class parser:
    def __init__(self, file_path):
        self.file_path = file_path
        self.od = 9
        self.mode = 0  # 3 is osu!mania; files without a Mode line are osu!
        self.column_count = -1
        self.columns = []
        self.note_starts = []
        self.note_ends = []
        self.note_types = []

    def process(self):
        # lines are read by the section they are in, as any of them can be missing: osu!lazer leaves out
        # the ones that are empty, like Source.
        section = ""
        with open(self.file_path, "r", encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("//"):
                    continue
                if line.startswith("[") and line.endswith("]"):
                    section = line
                elif section == "[General]":
                    self._read_mode(line)
                elif section == "[Difficulty]":
                    self._read_column_count(line)
                elif section == "[HitObjects]" and self.mode == MANIA and self.column_count > 0:
                    self._parse_hit_object(line)

    def _read_mode(self, line):
        key, _, value = line.partition(":")
        if key.strip() == "Mode":
            self.mode = int(value)

    def _read_column_count(self, line):
        key, _, value = line.partition(":")
        if key.strip() == "CircleSize":
            self.column_count = round(float(value))

    def _parse_hit_object(self, line):
        params = line.split(",")
        column = int(float(params[0]) * self.column_count // 512)
        # a note on the very edge still belongs to the column next to it.
        self.columns.append(max(0, min(column, self.column_count - 1)))
        self.note_starts.append(int(float(params[2])))
        note_type = int(params[3])
        self.note_types.append(note_type)
        self.note_ends.append(int(float(params[5].split(":")[0])) if note_type & 128 else 0)

    def get_parsed_data(self):
        return [
            self.column_count,
            self.columns,
            self.note_starts,
            self.note_ends,
            self.note_types,
            self.od,
        ]
