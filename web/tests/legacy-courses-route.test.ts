import assert from "node:assert/strict";
import path from "node:path";
import test from "node:test";

// Courses were removed upstream (1.7.0). Old bookmarks must land somewhere
// useful instead of a 404, without a permanent redirect that would outlive a
// decision to bring courses back.
test("legacy /courses URLs redirect temporarily to the learning dashboard", async () => {
  const nextConfig = require(path.resolve(process.cwd(), "next.config.js")) as {
    redirects?: () => Promise<
      Array<{ source: string; destination: string; permanent?: boolean; statusCode?: number }>
    >;
  };
  const redirects = await nextConfig.redirects!();
  const courses = redirects.filter((entry) => entry.source.startsWith("/courses"));
  assert.deepEqual(courses, [
    { source: "/courses/:path*", destination: "/learning", permanent: false },
  ]);
});
