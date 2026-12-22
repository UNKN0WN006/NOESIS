import { z } from 'zod'

const ItemSchema = z.object({ id: z.number(), name: z.string(), quantity: z.number() })
export type Item = z.infer<typeof ItemSchema>

export async function listItems(): Promise<Item[]> {
  const response = await fetch('/items/')
  return ItemSchema.array().parse(await response.json())
}
