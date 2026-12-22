cmake_minimum_required(VERSION 3.8)
project(dofbot_moveit)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

# find dependencies
find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(ament_index_cpp REQUIRED)
find_package(kdl_parser REQUIRED)
find_package(dofbot_info REQUIRED)
# dofbot_kinemarics.h 里 include 了 KDL 头文件，保险起见显式查找（找不到就注释掉这行）
find_package(orocos_kdl QUIET)

set(dependencies
  rclcpp
  ament_index_cpp
  kdl_parser
  dofbot_info
)

include_directories(
  include/${PROJECT_NAME}
)

# 预编译动态库 libdofbot_kinemarics.so 放在本包的 lib/ 下
# 网页（7）⑤ 用了 ${library_name} 却没定义它，这里补一个普通变量（不需要 add_library）
set(library_name dofbot_kinemarics)
link_directories(${CMAKE_CURRENT_SOURCE_DIR}/lib)

add_executable(dofbot_server src/dofbot_server.cpp)
target_link_libraries(dofbot_server ${library_name})
ament_target_dependencies(dofbot_server ${dependencies})
if(orocos_kdl_FOUND)
  ament_target_dependencies(dofbot_server orocos_kdl)
endif()

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  # the following line skips the linter which checks for copyrights
  set(ament_cmake_copyright_FOUND TRUE)
  # the following line skips cpplint (only works in a git repo)
  set(ament_cmake_cpplint_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()
endif()

install(TARGETS dofbot_server
  DESTINATION lib/${PROJECT_NAME}
)

# 把预编译的 .so 一起装到 lib/（网页原来的写法是 install(TARGETS ${library_name} ...)，
# 但那是 CMake 目标才成立的写法；这里是别人的预编译库，用 FILES 装才对）
install(FILES ${CMAKE_CURRENT_SOURCE_DIR}/lib/libdofbot_kinemarics.so
  DESTINATION lib)

ament_export_include_directories(include)
ament_export_libraries(${library_name})
ament_export_dependencies(${dependencies})

ament_package()

install(DIRECTORY launch
DESTINATION share/${PROJECT_NAME})

install(DIRECTORY rviz
DESTINATION share/${PROJECT_NAME})

install(DIRECTORY urdf
DESTINATION share/${PROJECT_NAME})

install(DIRECTORY meshes
DESTINATION share/${PROJECT_NAME})
