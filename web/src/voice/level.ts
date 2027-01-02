/** How loud each side is right now, 0 to 1. The call writes it, the garland reads it on every frame. Not React state: it changes 60 times a second. */
export const level = { customer: 0, agent: 0 };

/** A peak of the sound wave (0 to 1) as the ear hears it: a silent room is near 0, normal speech 0.6 to 1. */
export const loudness = (peak: number) => Math.min(1, Math.max(0, (20 * Math.log10(Math.max(peak, 1e-4)) + 45) / 35));
