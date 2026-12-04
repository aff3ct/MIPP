#!/bin/bash
set -x

cppcheck --version

mkdir cppcheck
#cppcheck --suppress=missingIncludeSystem -I./include/ --force --enable=all --std=c++11 -U_MSC_VER ./include/ 2> cppcheck_all.log
# the public headers of the ISAs other than the scalar one (mipp/{c,cpp}/<isa>/..., with --multi-isa-headers) are only
# preprocessor lines that include the headers of mipp/internal/: they are not checked (the ones of the scalar ISA,
# mipp/{c,cpp}/scalar/, are its code)
ISAS=$(ls ./include/mipp/internal/simd_ext/ | paste -sd '|' -)
find .\/include\/ -type f -follow -print | grep -E "\.(h|hpp|hxx|cpp)$" | grep -Ev "^\./include/mipp/(c|cpp)/($ISAS)/" > src_files.txt
if [ ! -s src_files.txt ]; then
	echo "No header to check in ./include/: cppcheck run failed :-(."
	exit 1
fi
wc -l < src_files.txt
# - no '-I': each header is checked alone, its includes are not followed ('missingInclude' is suppressed: about three
#   messages per header, and the main process of cppcheck compares each new message with all the previous ones, which
#   does not end with hundreds of thousands of headers)
# - '-q': no progress line per header (they exceed the size limit of the GitLab log)
# - the '#error' of the guards 'require_<isa>.h' (the public headers of an ISA included without this ISA) are expected
cppcheck -q -j $THREADS --language=c++ --suppress=missingIncludeSystem --suppress=missingInclude \
         --suppress='preprocessorErrorDirective:*/require_*.h' --force --enable=all --std=c++11 -U_MSC_VER \
         --file-list=src_files.txt 2> cppcheck/cppcheck_all.log
cat cppcheck/cppcheck_all.log | grep "error:"          > cppcheck/cppcheck_error.log
cat cppcheck/cppcheck_all.log | grep "warning:"        > cppcheck/cppcheck_warning.log
cat cppcheck/cppcheck_all.log | grep "performance:"    > cppcheck/cppcheck_performance.log
cat cppcheck/cppcheck_all.log | grep "style:"          > cppcheck/cppcheck_style.log
cat cppcheck/cppcheck_all.log | grep "portability:"    > cppcheck/cppcheck_portability.log
cat cppcheck/cppcheck_all.log | grep "information:"    > cppcheck/cppcheck_information.log
cat cppcheck/cppcheck_all.log | grep "unusedFunction:" > cppcheck/cppcheck_unusedFunction.log

COUNT=$(wc -l < cppcheck/cppcheck_error.log )

if [ $COUNT -gt 6 ]; then
	echo "Error count is $COUNT! cppcheck run failed :-(.";
	echo ""
	echo "Errors list:"
	cat cppcheck/cppcheck_error.log
	exit 1;
elif [ $COUNT -gt 0 ]; then
	echo "There is $COUNT false positive error.";
	echo ""
	echo "Errors list:"
	cat cppcheck/cppcheck_error.log
else
	echo "There is no error :-)."
fi

exit 0;