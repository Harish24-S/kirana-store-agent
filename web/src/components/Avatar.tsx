import type { Customer } from "../state/types";
import "./Avatar.css";

const PAINT = ["rose", "indigo", "teal", "peach", "leaf", "plum", "sky"];

export function Avatar({ customer }: { customer: Pick<Customer, "id" | "name"> }) {
  return <span className={`avatar paint-${PAINT[(customer.id + PAINT.length - 1) % PAINT.length]}`} aria-hidden>{customer.id ? customer.name[0] : "+"}</span>;
}
