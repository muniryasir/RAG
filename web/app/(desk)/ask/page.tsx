import { redirect } from "next/navigation";

/** The chat used to be a page of its own. Old links open the same conversation beside the files. */
export default async function Page({ searchParams }: { searchParams: Promise<{ c?: string }> }) {
  const { c } = await searchParams;
  redirect(c ? `/?chat=${encodeURIComponent(c)}` : "/");
}
