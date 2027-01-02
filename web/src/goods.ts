// How each product looks. Only looks: names, prices and stock come from the server.
// The colours are the goods' own (theme.css, --goods-*). Haldi (turmeric) and chilli are not among them: those two mean something.
import type { Product } from "./state/types";

export type Shape = "pouch" | "pillow" | "box" | "bottle" | "roll" | "tray" | "sack" | "loaf" | "soap";
export interface Look {
  /** The name on a tile. */
  name: string;
  shape: Shape;
  color: string;
}

const look = (name: string, shape: Shape, color: string): Look => ({ name, shape, color });

// Keys: the product's label, as the server sends it
const LOOKS: Record<string, Look> = {
  "Maggi Noodles": look("Maggi", "pouch", "sand"),
  "Yippee Magic Masala Noodles": look("Yippee", "pouch", "peach"),
  "Top Ramen Curry Noodles": look("Top Ramen", "pouch", "rose"),
  "Amul Taaza Milk": look("Amul milk", "pillow", "sky"),
  "Mother Dairy Toned Milk": look("Mother Dairy", "pillow", "indigo"),
  "Nandini Toned Milk": look("Nandini milk", "pillow", "mint"),
  "Parle-G Biscuits": look("Parle-G", "roll", "sand"),
  "Britannia Good Day Cashew": look("Good Day", "roll", "rose"),
  "Britannia Marie Gold": look("Marie Gold", "roll", "clay"),
  "Britannia Bourbon": look("Bourbon", "roll", "cocoa"),
  "India Gate Basmati Rice": look("Basmati rice", "sack", "teal"),
  "Sona Masoori Rice": look("Sona Masoori rice", "sack", "lilac"),
  "Aashirvaad Whole Wheat Atta": look("Aashirvaad atta", "sack", "clay"),
  "Pillsbury Chakki Fresh Atta": look("Pillsbury atta", "sack", "indigo"),
  "Toor Dal": look("Toor dal", "pouch", "sand"),
  "Moong Dal": look("Moong dal", "pouch", "leaf"),
  "Chana Dal": look("Chana dal", "pouch", "peach"),
  "Fortune Sunflower Oil": look("Fortune oil", "bottle", "sand"),
  "Saffola Gold Oil": look("Saffola oil", "bottle", "peach"),
  "Dhara Kachi Ghani Mustard Oil": look("Dhara oil", "bottle", "olive"),
  "Tata Tea Premium": look("Tata Tea", "box", "leaf"),
  "Red Label Tea": look("Red Label tea", "box", "clay"),
  "Sugar Loose": look("Sugar", "sack", "slate"),
  "Madhur Refined Sugar": look("Madhur sugar", "pouch", "sky"),
  "Lux Soap": look("Lux soap", "soap", "rose"),
  "Dettol Original Soap": look("Dettol soap", "soap", "leaf"),
  "Lifebuoy Soap": look("Lifebuoy soap", "soap", "clay"),
  "Lay's Magic Masala": look("Lay's Masala", "pouch", "indigo"),
  "Kurkure Masala Munch": look("Kurkure", "pouch", "peach"),
  "Haldiram's Aloo Bhujia": look("Aloo Bhujia", "pouch", "plum"),
  "Farm Eggs": look("6 eggs", "tray", "slate"),
  "Farm Eggs Tray": look("30 eggs", "tray", "plum"),
  "Modern White Bread": look("White bread", "loaf", "sky"),
  "Harvest Gold Brown Bread": look("Brown bread", "loaf", "clay"),
};

const SHAPES: Record<string, Shape> = { milk: "pillow", biscuit: "roll", tea: "box", soap: "soap", eggs: "tray", bread: "loaf", rice: "sack", atta: "sack", oil: "bottle" };

/** A product without an entry above still gets a pack, with the first words of its label. */
export const lookOf = (label: string, category = ""): Look =>
  LOOKS[label] ?? look(label.split(" ").slice(0, 2).join(" "), SHAPES[category] ?? "pouch", "slate");

/** The label without the server's help: an action carries only the full name ("Amul Taaza Milk 500ml"). */
export const labelOf = (name: string, products: Product[]) => products.find((p) => p.name === name)?.label ?? name;
export const shortName = (label: string) => lookOf(label).name;
/** The brand alone: "Amul khatam, isliye". */
export const brandOf = (label: string) => label.split(" ")[0];

/** The shelf's groups. A category that is not listed shows under "All". */
export const GROUPS: { name: string; of: string[] }[] = [
  { name: "Milk & bread", of: ["milk", "bread", "eggs"] },
  { name: "Noodles & snacks", of: ["noodles", "snacks"] },
  { name: "Biscuits", of: ["biscuit"] },
  { name: "Tea & sugar", of: ["tea", "sugar"] },
  { name: "Atta & dal", of: ["atta", "rice", "dal"] },
  { name: "Oil", of: ["oil"] },
  { name: "Soap", of: ["soap"] },
];
const FIRST = ["noodles", "milk", "bread", "biscuit", "eggs", "snacks", "tea", "soap", "sugar", "atta", "dal", "rice", "oil"];

/** What she just fetched comes first, then what this customer usually buys, then the rest. */
export function shelfOrder(products: Product[], usual: string[], fetched: number[]): Product[] {
  const place = (p: Product) => {
    const now = fetched.indexOf(p.id);
    if (now >= 0) return now - 1000;
    const often = usual.indexOf(p.label);
    if (often >= 0) return often - 100;
    const at = FIRST.indexOf(p.category);
    return at < 0 ? FIRST.length : at;
  };
  return [...products].sort((a, b) => place(a) - place(b) || a.id - b.id);
}
