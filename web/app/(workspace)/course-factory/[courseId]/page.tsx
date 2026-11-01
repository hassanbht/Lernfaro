import { Suspense } from "react";
import { CourseReview } from "@/components/course-factory/CourseReview";
import { LearningSkeleton } from "@/components/learning/LearningShell";

export default async function Page({
  params,
}: {
  params: Promise<{ courseId: string }>;
}) {
  const { courseId } = await params;
  return (
    <Suspense fallback={<LearningSkeleton />}>
      <CourseReview courseId={courseId} />
    </Suspense>
  );
}
