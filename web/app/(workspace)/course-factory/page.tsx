import { Suspense } from "react";
import { CourseFactoryPage } from "@/components/course-factory/CourseFactoryPage";
import { LearningSkeleton } from "@/components/learning/LearningShell";

export default function Page() {
  return (
    <Suspense fallback={<LearningSkeleton />}>
      <CourseFactoryPage />
    </Suspense>
  );
}
