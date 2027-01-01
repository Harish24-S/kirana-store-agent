// How each product looks on the shelf. Only looks: names, prices and stock come from the server.
// The colours are the goods' own (theme.css, --goods-*). Turmeric and ledger red are not among them: those two mean something.
import type { Product } from "./state/types";

export type Shape = "pouch" | "pillow" | "box" | "bottle" | "roll" | "tray" | "sack" | "loaf" | "bars";
export interface Look {
  /** The words on the pack, one or two lines. */
  words: string[];
  shape: Shape;
  color: string;
  width: number;
  /** In "usually buys ...", where "Amul" alone would not say what it is. */
  said?: string;
}

const look = (words: string, shape: Shape, color: string, width: number, said?: string): Look => ({
  words: words.split("/"), shape, color, width, said,
});

// Keys: the product's label, as the server sends it
const LOOKS: Record<string, Look> = {
  "Maggi Noodles": look("Maggi", "pouch", "leaf", 54),
  "Yippee Magic Masala Noodles": look("Yippee", "pouch", "plum", 56),
  "Top Ramen Curry Noodles": look("Top/Ramen", "pouch", "clay", 56),
  "Amul Taaza Milk": look("Amul", "pillow", "sky", 50, "Amul milk"),
  "Mother Dairy Toned Milk": look("Mother/Dairy", "pillow", "mint", 54, "Mother Dairy milk"),
  "Nandini Toned Milk": look("Nandini", "pillow", "lilac", 58, "Nandini milk"),
  "Parle-G Biscuits": look("Parle-G", "roll", "sand", 74),
  "Britannia Good Day Cashew": look("Good Day", "roll", "indigo", 84),
  "Britannia Marie Gold": look("Marie", "roll", "rose", 66),
  "Britannia Bourbon": look("Bourbon", "roll", "cocoa", 76),
  "India Gate Basmati Rice": look("Basmati", "sack", "teal", 58, "basmati rice"),
  "Sona Masoori Rice": look("Sona/Masoori", "sack", "sand", 60, "Sona Masoori rice"),
  "Aashirvaad Whole Wheat Atta": look("Aashirvaad", "sack", "clay", 77, "Aashirvaad atta"),
  "Pillsbury Chakki Fresh Atta": look("Pillsbury", "sack", "indigo", 64, "Pillsbury atta"),
  "Toor Dal": look("Toor/Dal", "pouch", "sand", 44),
  "Moong Dal": look("Moong/Dal", "pouch", "leaf", 52),
  "Chana Dal": look("Chana/Dal", "pouch", "cocoa", 50),
  "Fortune Sunflower Oil": look("Fortune", "pillow", "peach", 56, "Fortune oil"),
  "Saffola Gold Oil": look("Saffola", "bottle", "slate", 54, "Saffola oil"),
  "Dhara Kachi Ghani Mustard Oil": look("Dhara", "bottle", "olive", 48, "Dhara oil"),
  "Tata Tea Premium": look("Tata/Tea", "box", "teal", 46),
  "Red Label Tea": look("Red/Label", "box", "cocoa", 48),
  "Sugar Loose": look("Sugar", "sack", "lilac", 52),
  "Madhur Refined Sugar": look("Madhur", "pouch", "sky", 56, "Madhur sugar"),
  "Lux Soap": look("Lux", "bars", "rose", 46, "Lux soap"),
  "Dettol Original Soap": look("Dettol", "bars", "olive", 56, "Dettol soap"),
  "Lifebuoy Soap": look("Lifebuoy", "bars", "peach", 68, "Lifebuoy soap"),
  "Lay's Magic Masala": look("Lay's", "pouch", "indigo", 56),
  "Kurkure Masala Munch": look("Kurkure", "pouch", "peach", 66),
  "Haldiram's Aloo Bhujia": look("Aloo/Bhujia", "pouch", "slate", 60, "aloo bhujia"),
  "Farm Eggs": look("6 eggs", "tray", "slate", 56, "eggs"),
  "Farm Eggs Tray": look("30 eggs", "tray", "plum", 66, "egg tray"),
  "Modern White Bread": look("White/Bread", "loaf", "sky", 56, "white bread"),
  "Harvest Gold Brown Bread": look("Brown/Bread", "loaf", "clay", 56, "brown bread"),
};

const SHAPES: Record<string, Shape> = { milk: "pillow", biscuit: "roll", tea: "box", soap: "bars", eggs: "tray", bread: "loaf", rice: "sack", atta: "sack" };

/** A product without an entry above still gets a pack, with the first words of its label. */
export function lookOf(label: string, category = ""): Look {
  if (LOOKS[label]) return LOOKS[label];
  const words = label.split(" ").slice(0, 2);
  return { words, shape: SHAPES[category] ?? "pouch", color: "slate", width: Math.max(48, 14 + 8 * Math.max(...words.map((w) => w.length))) };
}

/** The label without the server's help: an action carries only the full name ("Amul Taaza Milk 500ml"). */
export const labelOf = (name: string, products: Product[]) => products.find((p) => p.name === name)?.label ?? name;
export const shortName = (label: string) => lookOf(label).words.join(" ");
export const saidName = (label: string) => lookOf(label).said ?? shortName(label);

// What the demo needs first, so that it is in view on a phone too. A category not listed here goes on the last board.
const BOARDS = [
  ["noodles", "milk", "bread", "eggs", "tea"],
  ["biscuit", "snacks", "soap"],
  ["atta", "rice", "dal", "oil", "sugar"],
];

/** Boards of groups (one group = one category) of products. */
export function boardsOf(products: Product[]): Product[][][] {
  const known = new Set(BOARDS.flat());
  const others = [...new Set(products.map((p) => p.category))].filter((c) => !known.has(c));
  return BOARDS.map((board, i) => (i === BOARDS.length - 1 ? [...board, ...others] : board))
    .map((board) => board.map((c) => products.filter((p) => p.category === c)).filter((group) => group.length));
}
