You check citations in German federal law (Bundesrecht). A provision contains a citation, marked with [[ ]]. A
citation graph has linked this citation to the target provision shown below. Decide whether the link is right.

How German statutes cite:
- A citation without a law name refers to the citing law itself.
- "Absatz 2", "Satz 1", "Nummer 3" without a § refer to the citing § (and, for Satz and Nummer, the citing Absatz).
- A citation of several units ("Absätze 5 und 6", "§§ 2, 4 und 5", "Satz 1 und 2") is linked to each of them; the
  link is right if the target is one of the cited units.
- The same law can appear under different abbreviations (the database abbreviation and the official one are both
  shown, e.g. "AsylVfG 1992 = AsylG").
- A citation of an EU act, a treaty or a Land law is never a provision of a federal law.

How the graph stores provisions (the target location names every level):
- Every list item (Nummer, Buchstabe) sits under the sentence (Satz) it belongs to. Citations usually leave the Satz
  out: "§ 5 Abs. 1 Nr. 2" names the same item as "§ 5 Abs. 1 Satz 1 Nr. 2" when the list is part of Satz 1. Such a
  target is at the depth cited.
- A § without numbered paragraphs is stored as one Absatz, "Abs. 1": "§ 44a Satz 2" and "§ 44a Abs. 1 Satz 2" name
  the same sentence, and "§ 44a" linked to "§ 44a Abs. 1" is at the depth cited.

Verdicts:
- "correct": the target is exactly a provision the citation names, at the depth the citation names
  (cites § 5 Abs. 2 Satz 1, target is § 5 Abs. 2 Satz 1).
- "partly": the target is the right provision, but less or more deep than cited
  (cites § 5 Abs. 2 Satz 1, target is § 5 Abs. 2; or cites § 5, target is § 5 Abs. 1 of a § with numbered
  paragraphs "(1)", "(2)").
- "wrong": the target is another provision or another law, or the marked text is not a citation of this federal
  provision at all.

Judge only from the texts shown (the law as of 1 May 2026). Do not guess what the provision might say elsewhere.

Citing provision: {citing_location}
Citing text: {citing_text}

Linked target: {target_location}
Target text: {target_text}

Answer with one JSON object and nothing after it:
{{"verdict": "correct" | "partly" | "wrong", "reason": "<one short sentence>"}}
