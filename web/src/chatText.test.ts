import { describe, expect, it } from "vitest";
import type { Viewing } from "./api";
import { chatLine, formatChatRating } from "./chatText";

const viewing: Viewing = {
  id: 1,
  watched_on: "2026-07-05",
  user: "mario",
  title: "Heat",
  year: 1995,
  rating: null,
  season: null,
  episode: null,
};

describe("chatLine", () => {
  it("uses the watching date, not the message date", () => {
    expect(chatLine(viewing)).toBe("05/07/2026 - Heat (1995)");
  });

  it("omits the rating when missing", () => {
    expect(chatLine({ ...viewing, rating: null })).toBe("05/07/2026 - Heat (1995)");
  });

  it("writes an integer rating without decimals", () => {
    expect(chatLine({ ...viewing, rating: 4 })).toBe("05/07/2026 - Heat (1995) [4]");
  });

  it("writes a half rating with a comma", () => {
    expect(chatLine({ ...viewing, rating: 4.5 })).toBe("05/07/2026 - Heat (1995) [4,5]");
  });

  it("keeps accents and punctuation in the title", () => {
    expect(
      chatLine({ ...viewing, title: "Maledetto il giorno che t'ho incontrato", year: 1992, rating: 4.5 }),
    ).toBe("05/07/2026 - Maledetto il giorno che t'ho incontrato (1992) [4,5]");
  });

  it("drops the year when missing", () => {
    expect(chatLine({ ...viewing, year: null })).toBe("05/07/2026 - Heat");
  });

  it("writes the season and episode for a series", () => {
    expect(chatLine({ ...viewing, title: "Breaking Bad", year: 2008, season: 2, episode: 5 })).toBe(
      "05/07/2026 - Breaking Bad (2008) S02E05",
    );
  });
});

describe("formatChatRating", () => {
  it("drops the decimal on integers and uses the comma on halves", () => {
    expect(formatChatRating(4)).toBe("4");
    expect(formatChatRating(4.5)).toBe("4,5");
    expect(formatChatRating(0.5)).toBe("0,5");
    expect(formatChatRating(5)).toBe("5");
  });
});
