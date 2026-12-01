import mongoose from "mongoose";

// Connects to MONGODB_URI, or (when it is empty) starts a throwaway in-memory MongoDB.
// The in-memory mode is for local development without Docker and for the E2E tests.
export async function connectDb(uri: string | undefined): Promise<() => Promise<void>> {
  let stopMemory: (() => Promise<boolean>) | undefined;
  if (!uri) {
    const { MongoMemoryServer } = await import("mongodb-memory-server");
    const mem = await MongoMemoryServer.create();
    uri = mem.getUri("triage");
    stopMemory = () => mem.stop();
    console.log("MONGODB_URI not set: using an in-memory MongoDB (data is lost on restart)");
  }
  await mongoose.connect(uri);
  return async () => {
    await mongoose.disconnect();
    await stopMemory?.();
  };
}
