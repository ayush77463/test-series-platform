import time
import app
import data_loader
import cProfile

print("Profiling discover_tests()...")
start = time.time()
tests = data_loader.discover_tests(app.QUESTIONS_DIR)
dur = time.time() - start
print(f"Time: {dur:.2f} sec")
print(f"Tests discovered: {len(tests)}")

print("\nProfiling load_test() on one test...")
start = time.time()
test_id = 'CSE 2027-Full Test-1 (Mock test-1)'
test = data_loader.load_test(app.QUESTIONS_DIR, 'cse_2027_full_test_1_mock_test_1')
dur2 = time.time() - start
print(f"Time: {dur2:.2f} sec")

